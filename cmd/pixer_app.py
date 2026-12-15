#!/usr/bin/env python3
"""CLI entry point for the Pixer e-ink application.

Wires a ``DisplayRenderer`` implementation (``SimRenderer`` for local PNG
simulation or ``PixerRenderer`` for real hardware) into ``AppController`` via
dependency injection alongside ``DataSyncService``, switchable UI pages,
interactive terminal key controls, and an optional HTTP live remote panel.
"""

from __future__ import annotations

import argparse
import math
import signal
import sys
import tempfile
from functools import partial
from importlib import import_module
from pathlib import Path
from typing import Optional, Sequence

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from internal.app import AppController, AppRemoteServer, KeyEvent, TerminalKeyReader
from internal.data import (
    DataSource,
    DataSyncService,
    FileStateCache,
    HttpJsonDataSource,
    LocalSystemDataSource,
    MockDataSource,
    OpenMeteoWeatherProvider,
)
from internal.ui.pages import create_pages
from pixer import CLEAN, FAST, FIRMWARE, WAVEFORMS, discover as discover_pixer
from pixer.hal import DisplayRenderer, FlushResult, PixerError, PixerRenderer, SimRenderer

DEFAULT_HARDWARE_PORT = 6000
_PARTIAL_WAVEFORMS = tuple(w for w in WAVEFORMS if w != CLEAN)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pixer_app",
        description="Pixer 1872x1404 e-ink dashboard application (simulator & hardware CLI).",
    )
    parser.add_argument(
        "--sim",
        action="store_true",
        help="Run against local SimRenderer PNG simulator with MockDataSource.",
    )
    parser.add_argument(
        "--sim-output",
        default="./sim_output",
        help="Directory for simulated PNG frames (default: ./sim_output).",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Pixer frame IP/hostname for real-hardware PixerRenderer.",
    )
    parser.add_argument(
        "--discover",
        action="store_true",
        help="Auto-discover a Pixer frame on the local network when --host is omitted.",
    )
    parser.add_argument(
        "--network",
        default=None,
        help="Optional IPv4 CIDR network to scan with --discover (e.g. 10.1.7.0/24).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_HARDWARE_PORT,
        help=f"Pixer frame TCP port (default: {DEFAULT_HARDWARE_PORT}).",
    )
    parser.add_argument(
        "--firmware",
        choices=FIRMWARE,
        default="partial",
        help="Target firmware mode (default: partial).",
    )
    parser.add_argument(
        "--probe",
        action="store_true",
        help="Probe the Pixer frame with #TEST# during hardware initialization.",
    )
    parser.add_argument(
        "--min-battery",
        type=int,
        default=None,
        help="Pause hardware flushes if frame battery drops below this percentage (0-100).",
    )
    parser.add_argument(
        "--full-waveform",
        choices=WAVEFORMS,
        default=CLEAN,
        help=f"Hardware waveform for full refreshes (default: {CLEAN}).",
    )
    parser.add_argument(
        "--partial-waveform",
        choices=_PARTIAL_WAVEFORMS,
        default=FAST,
        help=f"Hardware waveform for partial refreshes (default: {FAST}).",
    )
    parser.add_argument(
        "--full-refresh-after",
        type=float,
        default=None,
        help="Force a full refresh once this many seconds elapsed since the last full flush.",
    )
    parser.add_argument(
        "--page-interval",
        type=float,
        default=60.0,
        metavar="SECONDS",
        help="Time on each page in --live mode (default: 60 seconds, 0 disables rotation).",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=60.0,
        help="Background data-sync polling interval in seconds (default: 60.0).",
    )
    parser.add_argument(
        "--data-url",
        default=None,
        help="Optional HTTP JSON endpoint for live data; defaults to offline MockDataSource.",
    )
    parser.add_argument(
        "--local-data",
        action="store_true",
        help="Use live local clock, host telemetry, and hardware battery/firmware probe.",
    )
    parser.add_argument(
        "--sensor-host",
        help="Read a Daikin G2 (OpenIoT) on Status using its .local name or private IPv4 address (implies --local-data).",
    )
    parser.add_argument(
        "--overlay-json",
        default=None,
        help="Optional local JSON file supplying headline, todos, and weather for --local-data.",
    )
    parser.add_argument(
        "--city",
        default=None,
        help="City name for weather conditions (e.g. Hangzhou, Shanghai, Tokyo, San Francisco).",
    )
    parser.add_argument(
        "--live-weather",
        action="store_true",
        help="Fetch live Open-Meteo weather conditions for --city (auto-enabled with --local-data).",
    )
    parser.add_argument(
        "--no-live-weather",
        action="store_true",
        help="Disable live Open-Meteo network weather lookups and stay strictly offline.",
    )
    parser.add_argument(
        "--cache-path",
        default=None,
        help="Optional local JSON cache path for FileStateCache.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run the continuous background polling and interactive event loop until interrupted.",
    )
    parser.add_argument(
        "--no-keys",
        action="store_true",
        help="Disable interactive terminal keyboard controls in --live mode.",
    )
    parser.add_argument(
        "--web-port",
        type=int,
        default=None,
        help="Optional HTTP port for the interactive web remote and live PNG preview.",
    )
    parser.add_argument(
        "--web-bind",
        default="127.0.0.1",
        help="Bind host for --web-port (default: 127.0.0.1).",
    )
    return parser


def _format_flush(step_label: str, page_id: str, result: Optional[FlushResult]) -> str:
    if result is None:
        return f"[{step_label}] page={page_id} mode=noop"
    region_str = (
        f" region=({result.region.x},{result.region.y},{result.region.width},{result.region.height})"
        if result.region is not None
        else ""
    )
    degraded_str = f" degraded=True ({result.reason})" if result.degraded else ""
    path_str = f" png={result.output_path}" if result.output_path is not None else ""
    return (
        f"[{step_label}] page={page_id} mode={result.mode}{region_str}"
        f" sent={result.sent}B{degraded_str}{path_str}"
    )


def _resolve_host(args: argparse.Namespace) -> Optional[str]:
    if args.host:
        return str(args.host)
    if args.discover:
        found = discover_pixer(network=args.network, port=args.port)
        if not found:
            raise PixerError(
                f"no Pixer frames discovered on port {args.port}"
                + (f" ({args.network})" if args.network else "")
            )
        return found[0]
    return None


def _create_renderer(args: argparse.Namespace) -> DisplayRenderer:
    if args.sim:
        return SimRenderer(output_dir=args.sim_output, firmware=args.firmware)
    host = _resolve_host(args)
    if host:
        return PixerRenderer(
            host=host,
            port=args.port,
            firmware=args.firmware,
            probe=bool(getattr(args, "probe", False)),
            min_battery=getattr(args, "min_battery", None),
            full_waveform=getattr(args, "full_waveform", CLEAN),
            partial_waveform=getattr(args, "partial_waveform", FAST),
        )
    raise ValueError("either --sim, --host, or --discover must be specified")


def _create_data_source(
    args: argparse.Namespace,
    renderer: Optional[DisplayRenderer] = None,
) -> DataSource:
    city = getattr(args, "city", None)
    live_weather = bool(getattr(args, "live_weather", False))
    no_live_weather = bool(getattr(args, "no_live_weather", False))

    sensor_provider = None
    if args.sensor_host is not None:
        # Reuse the standalone Hub app's protocol decoder and per-sensor freshness checks.
        openiot = import_module("hub.apps.indoor-air.openiot")
        host = openiot.local_host(args.sensor_host, "--sensor-host")
        sensor_provider = partial(openiot.fetch, host)

    if sensor_provider or getattr(args, "local_data", False) or (live_weather and not no_live_weather):
        status_provider = renderer.status if isinstance(renderer, PixerRenderer) else None
        weather_provider = None if no_live_weather else OpenMeteoWeatherProvider()
        return LocalSystemDataSource(
            firmware_label=args.firmware,
            status_provider=status_provider,
            sensor_provider=sensor_provider,
            weather_provider=weather_provider,
            overlay_path=getattr(args, "overlay_json", None),
            city=city,
        )
    if args.data_url and not args.sim:
        return HttpJsonDataSource(args.data_url)
    if city:
        return MockDataSource(city=city)
    return MockDataSource()


def _run_sim_sequence(controller: AppController, data_sync: DataSyncService) -> list[Optional[FlushResult]]:
    """Execute the default 4-step end-to-end simulation flow."""
    results: list[Optional[FlushResult]] = []

    res1 = controller.start()
    results.append(res1)
    print(_format_flush("1/4 cold-start", controller.current_page.spec.page_id, res1))

    for tick in (1, 2):
        next_state = data_sync.sync_once()
        controller.post_data_update(next_state)
        res = controller.step(timeout=1.0)
        results.append(res)
        print(_format_flush(f"{tick + 1}/4 data-update-{tick}", controller.current_page.spec.page_id, res))

    controller.post_key(KeyEvent.NEXT_PAGE)
    res4 = controller.step(timeout=1.0)
    results.append(res4)
    print(_format_flush("4/4 key-next-page", controller.current_page.spec.page_id, res4))
    return results


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if not args.sim and not args.host and not args.discover:
        parser.error("specify --sim for local PNG simulation, --host <IP>, or --discover for hardware")
    if not math.isfinite(args.page_interval) or args.page_interval < 0:
        parser.error("--page-interval must be finite and non-negative")
    if args.sensor_host is not None and args.data_url:
        parser.error("--sensor-host cannot be combined with --data-url")

    try:
        renderer = _create_renderer(args)
        source = _create_data_source(args, renderer=renderer)
    except (PixerError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    pages = create_pages()

    temp_dir: Optional[tempfile.TemporaryDirectory] = None
    try:
        if args.cache_path:
            cache_file = Path(args.cache_path)
        else:
            temp_dir = tempfile.TemporaryDirectory(prefix="pixer_app_cache_")
            cache_file = Path(temp_dir.name) / "state_cache.json"

        cache = FileStateCache(cache_file)
        controller_holder: list[Optional[AppController]] = [None]

        def _on_live_update(state: object) -> None:
            ctrl = controller_holder[0]
            if ctrl is not None:
                ctrl.post_data_update(state)  # type: ignore[arg-type]

        def _on_flush_error(exc: Exception) -> None:
            print(f"[flush-error] {exc}", file=sys.stderr)

        data_sync = DataSyncService(
            source=source,
            cache=cache,
            poll_interval=args.poll_interval,
            on_update=_on_live_update if args.live else None,
        )
        controller = AppController(
            renderer=renderer,
            pages=pages,
            data_sync=data_sync,
            full_refresh_after=args.full_refresh_after,
            page_interval=args.page_interval if args.live else 0.0,
            resilient_flushes=bool(args.live),
            on_flush_error=_on_flush_error if args.live else None,
        )
        controller_holder[0] = controller

        key_reader: Optional[TerminalKeyReader] = None
        remote_server: Optional[AppRemoteServer] = None
        prev_sigterm = None
        try:
            if args.live:
                res = controller.start()
                print(_format_flush("start", controller.current_page.spec.page_id, res))
                data_sync.start()
                if args.web_port is not None:
                    remote_server = AppRemoteServer(
                        controller,
                        host=args.web_bind,
                        port=args.web_port,
                    )
                    remote_server.start()
                    print(f"[remote] listening on {remote_server.url}")
                if not args.no_keys:
                    key_reader = TerminalKeyReader(controller)
                    key_reader.start()
                    print("[keys] n/-> next | p/<- prev | 1-3 page | r full-refresh | s sync | q quit")

                def _handle_sigterm(signum: int, frame: object) -> None:
                    controller.post_key(KeyEvent.QUIT)

                try:
                    prev_sigterm = signal.signal(signal.SIGTERM, _handle_sigterm)
                except ValueError:
                    prev_sigterm = None

                try:
                    controller.run_loop()
                except KeyboardInterrupt:
                    controller.handle_key(KeyEvent.QUIT)
            elif args.sim:
                _run_sim_sequence(controller, data_sync)
            else:
                res = controller.start()
                print(_format_flush("start", controller.current_page.spec.page_id, res))
        finally:
            if prev_sigterm is not None:
                try:
                    signal.signal(signal.SIGTERM, prev_sigterm)
                except ValueError:
                    pass
            if key_reader is not None:
                key_reader.stop()
            if remote_server is not None:
                remote_server.stop()
            controller.stop()
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
