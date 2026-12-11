#!/usr/bin/env python3
"""CLI entry point for the Pixer e-ink application.

Wires a ``DisplayRenderer`` implementation (``SimRenderer`` for local PNG
simulation or ``PixerRenderer`` for real hardware) into ``AppController`` via
dependency injection alongside ``DataSyncService`` and the switchable UI pages.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path
from typing import Optional, Sequence

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from internal.app import AppController, KeyEvent
from internal.data import (
    DataSource,
    DataSyncService,
    FileStateCache,
    HttpJsonDataSource,
    MockDataSource,
)
from internal.ui.pages import create_pages
from pixer import FIRMWARE
from pixer.hal import DisplayRenderer, FlushResult, PixerRenderer, SimRenderer

DEFAULT_HARDWARE_PORT = 6000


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
        "--cache-path",
        default=None,
        help="Optional local JSON cache path for FileStateCache.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run the continuous background polling and event loop until interrupted.",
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


def _create_renderer(args: argparse.Namespace) -> DisplayRenderer:
    if args.sim:
        return SimRenderer(output_dir=args.sim_output, firmware=args.firmware)
    if args.host:
        return PixerRenderer(host=args.host, port=args.port, firmware=args.firmware)
    raise ValueError("either --sim or --host must be specified")


def _create_data_source(args: argparse.Namespace) -> DataSource:
    if args.data_url and not args.sim:
        return HttpJsonDataSource(args.data_url)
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

    if not args.sim and not args.host:
        parser.error("specify --sim for local PNG simulation or --host <IP> for hardware")

    renderer = _create_renderer(args)
    source = _create_data_source(args)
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

        data_sync = DataSyncService(
            source=source,
            cache=cache,
            poll_interval=args.poll_interval,
            on_update=_on_live_update if args.live else None,
        )
        controller = AppController(renderer=renderer, pages=pages, data_sync=data_sync)
        controller_holder[0] = controller

        try:
            if args.live:
                res = controller.start()
                print(_format_flush("start", controller.current_page.spec.page_id, res))
                data_sync.start()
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
            controller.stop()
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
