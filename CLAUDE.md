# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

This repository implements a `/diagram` Claude Code skill that generates professional PNG diagrams from text descriptions using a 3-phase pipeline: SVG blueprint creation → SVG critique/fix → PNG generation via Gemini Imagen 3.

## Key Files

- `generate.py` — The image generation script. Takes an SVG blueprint and produces a PNG via Gemini Imagen 3 (with cairosvg as fallback).
- `.claude/skills/diagram/SKILLS.md` — Full specification for the `/diagram` skill, including SVG layout rules, color palettes, and critique checklist.

## Running the Script

```bash
# Basic usage
python3 generate.py diagram_blueprint.svg

# With options
python3 generate.py diagram_blueprint.svg --style mono --output arch.png
python3 generate.py diagram_blueprint.svg --no-images --aspect-ratio 1:1
python3 generate.py diagram_blueprint.svg --svg   # SVG-only output, no Imagen call
python3 generate.py diagram_blueprint.svg --credits "@yourhandle"
```

## Environment Variables

```bash
export GEMINI_API_KEY="your-key"   # Required for Imagen 3 (also used for Gemini Flash prompt building)
export IMAGEN_API_KEY="your-key"   # Optional separate key for Imagen (falls back to GEMINI_API_KEY)
export TAVILY_API_KEY="your-key"   # Optional; enables reference image search via Tavily
```

## Dependencies

```bash
pip install requests        # Required
pip install cairosvg        # Optional; used as fallback if Imagen 3 is unavailable
```

## Architecture: How `generate.py` Works

1. **Parse SVG** — reads the input SVG and finds `<image data-search="...">` placeholders
2. **Fetch reference images** — searches Tavily for each placeholder query, downloads the best match; local `--reference-folder` takes priority
3. **Build Imagen prompt** — if reference images were found and `GEMINI_API_KEY` is set, uses Gemini Flash (`gemini-2.0-flash`) multimodally to write a richer prompt; otherwise uses a simple text-extraction fallback
4. **Generate PNG** — calls Imagen 3 (`imagen-3.0-generate-002`) with the prompt; falls back to `cairosvg` direct SVG render if Imagen fails or no API key is set
5. **Output** — prints the output file path to stdout; all logs go to stderr

## Skill Pipeline (invoked via `/diagram`)

The skill defined in `.claude/skills/diagram/SKILLS.md` drives Claude through:

1. **Phase 1** — Generate `diagram_blueprint.svg` following strict SVG layout rules (canvas dimensions per aspect ratio, color palette, arrowhead markers, image placeholders)
2. **Phase 2** — Critique sub-agent: parse every element's bounding box, check for overlaps, clipped text, missing markers, edge violations; fix and re-check until all pass
3. **Phase 3** — Run `generate.py` with appropriate flags
4. **Phase 4** — Report results to user (output path, style used, generation method, reference images fetched)

## SVG Layout Constraints (enforced during critique)

- Minimum 60px padding from all SVG edges
- Minimum 24px gap between any two elements
- No text below `font-size="16"`
- Arrow paths must end at box edges, not inside boxes (`marker-end="url(#arrow)"`)
- All text must fit within parent containers with at least 12px padding
