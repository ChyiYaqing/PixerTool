## Community App Submission

- **App ID**: `` (path: `hub/apps/<id>`)
- **Summary**:

## Checklist

- [ ] App directory lives under `hub/apps/<id>` with `pixer-app.json`, `app.py`, `README.md`, and `LICENSE` (no symlinks).
- [ ] `python -m pixer.hub check hub/apps/<id> --out-png preview.png` passed with zero errors.
- [ ] Offline deterministic preview (`ctx.preview=True`) verified visually on the rendered 1872x1404 grayscale PNG.
- [ ] `LICENSE` file is included and matches `license` in `pixer-app.json`.
- [ ] Declared `network` hostnames and `requires` (`[]` or `["pillow"]`) accurately reflect runtime behavior.
