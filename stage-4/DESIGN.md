# Stage 2 dashboard design

- Users: operations staff monitoring open security exposures across deployments.
- Decision: which exposure needs attention first, and whether a package upgrade can clear it.
- Visual idea: a restrained incident ledger with a small risk bar, like a control-room queue.
- Palette: `--ink: #15211f`, `--muted: #51615d`, `--paper: #f4f3ed`, `--line: #c8cec6`, `--accent: #176b55`, `--danger: #a33b2c`, `--panel: #ffffff`.
- Contrast: body text `#15211f` on `#f4f3ed`; danger and accent labels remain text-led.
- Type scale: 12 / 14 / 16 / 22 / 32 px; figures use tabular numerals.
- Spacing: 4, 8, 12, 16, 24, 32 px.
- Motion: 180 ms ease-out for state changes and bar growth; no motion when reduced motion is requested.
- At 390 px: single column, summary metrics wrap, exposure records become labelled stacked rows.
- At 1440 px: summary strip above a wide ledger with a compact ecosystem filter.
- Dark mode: swap text, paper, line and panel custom properties while preserving contrast.
