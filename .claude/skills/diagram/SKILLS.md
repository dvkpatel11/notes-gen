# Diagram Generation Skill

Generate a high-quality PNG diagram from a text description using a 3-phase pipeline:

1. Generate an SVG blueprint
2. Critique and fix the SVG
3. Run `generate.py` to produce the final PNG via Gemini Imagen 3

---

## Usage

```
/diagram <description> [flags]
```

**Flags:**
| Flag | Default | Description |
|------|---------|-------------|
| `--style color\|mono` | `color` | Visual style |
| `--aspect-ratio 16:9\|4:3\|1:1\|9:16` | `16:9` | Output dimensions |
| `--output <path>` | `diagram.png` | Output file path |
| `--no-images` | false | Skip Tavily image search |
| `--svg` | false | Output SVG only (no Imagen) |
| `--credits <text>` | none | Credits watermark at bottom |
| `--prompt <text>` | none | Extra text appended to Imagen prompt |
| `--reference-folder <path>` | none | Folder with local reference images |

---

## Phase 1: Generate SVG Blueprint

Create `diagram_blueprint.svg` in the current working directory.

### Canvas Dimensions

Choose based on `--aspect-ratio`:
| Ratio | width | height | viewBox |
|-------|-------|--------|---------|
| `16:9` (default) | `1920` | `1080` | `0 0 1920 1080` |
| `4:3` | `1600` | `1200` | `0 0 1600 1200` |
| `1:1` | `1080` | `1080` | `0 0 1080 1080` |
| `9:16` | `1080` | `1920` | `0 0 1080 1920` |

### Color Style — `color` (default)

```
Background gradient:  #0a0e27 → #1a1f3e  (dark navy/indigo)
Box fills (rotate):   #1e3a5f  #2d1b69  #1b4d3e  #4a1942  #2d3748
Box borders:          #00d4ff  #7c3aed  #10b981  #f59e0b  #ef4444
Primary text:         #ffffff
Secondary text:       #94a3b8
Arrow stroke:         #64748b
Title text:           #ffffff  bold  48px
Section headers:      #e2e8f0  600-weight  28px
Body text:            #ffffff  20px
Small labels:         #94a3b8  16px (minimum size)
```

Always include a gradient definition and a dark background rect. Use `rx="12"` on boxes for rounded corners. Add `filter: drop-shadow` on key elements for depth.

### Color Style — `mono`

Choose one of:

- **Digital**: background `#0a0a0a`, text `#ffffff`, borders `#4b5563`, boxes `#1a1a1a`
- **Print**: background `#ffffff`, text `#111827`, borders `#374151`, boxes `#f9fafb`

Claude should pick whichever looks best for the content, or ask the user.

### Required SVG Template

Every SVG must start with:

```xml
<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080" font-family="system-ui, -apple-system, sans-serif">
  <title>Diagram Title Here</title>
  <defs>
    <!-- Arrowhead marker (required for any arrows) -->
    <marker id="arrow" markerWidth="10" markerHeight="7" refX="9" refY="3.5" orient="auto">
      <polygon points="0 0, 10 3.5, 0 7" fill="#64748b"/>
    </marker>
    <!-- Background gradient (color style) -->
    <linearGradient id="bgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" style="stop-color:#0a0e27"/>
      <stop offset="100%" style="stop-color:#1a1f3e"/>
    </linearGradient>
  </defs>

  <!-- Background -->
  <rect width="1920" height="1080" fill="url(#bgGrad)"/>
  <!-- or mono: <rect width="1920" height="1080" fill="#ffffff"/> -->

  <!-- Title -->
  <text x="960" y="72" text-anchor="middle" font-size="48" font-weight="bold" fill="#ffffff">Diagram Title</text>
  <!-- Optional decorative underline -->
  <line x1="360" y1="90" x2="1560" y2="90" stroke="#00d4ff" stroke-width="2" opacity="0.6"/>

  <!-- Content goes here -->

</svg>
```

### Layout Rules (CRITICAL — violations must be caught in critique)

- **Edge padding**: minimum `60px` from all SVG edges to any content
- **Element gap**: minimum `24px` between any two elements
- **Box minimum size**: `160 × 80px`
- **Never overlap**: no two elements share any pixel space
- **Never clip text**: all text must fit within its parent container with at least 12px padding
- **Arrow tips**: always use `marker-end="url(#arrow)"` and ensure the path endpoint is at the target box edge, not inside it
- **Consistent alignment**: elements in the same row share the same y-coordinate; elements in the same column share the same x-coordinate

### Layout Patterns

Choose the best layout for the content:

**Flow diagram** — steps connected left-to-right or top-to-bottom

```
[Step 1] ──→ [Step 2] ──→ [Step 3] ──→ [Step 4]
```

**Hierarchy / Tree** — root at top, branches below

```
         [Root]
        /       \
  [Child A]  [Child B]
```

**Grid** — equal-sized cards in rows and columns

**Comparison** — two or more columns side by side with a central divider

**Process with phases** — vertical swimlanes or horizontal bands grouping steps by phase

### Image Placeholders

To embed a reference image/logo, add an `<image>` element with `data-search`:

```xml
<image
  data-search="google gemini logo transparent"
  id="gemini_logo"
  x="100" y="200" width="80" height="80"
  href="data:,"
/>
```

The generation script will search Tavily for `data-search` text and replace `href="data:,"` with the found image. Use specific queries like `"openai logo transparent png"` for better results.

---

## Phase 2: Critique Sub-Agent

After writing the SVG, immediately read it back and check for every item below. Fix all issues found, then re-read and check again. Repeat until all checks pass.

### Critical — must fix before proceeding

- [ ] Any two `<rect>`, `<circle>`, `<image>`, or `<text>` elements overlap in pixel space
- [ ] Any `<text>` extends beyond its containing `<rect>` (check x+width vs rect x+width, same for y)
- [ ] Arrowhead marker `id="arrow"` is missing from `<defs>`
- [ ] Any `<path>` or `<line>` using arrows is missing `marker-end="url(#arrow)"`
- [ ] Arrow path endpoints are inside target boxes instead of at the box edge
- [ ] Any text is below `font-size="16"`
- [ ] Any element is within 60px of the SVG edges

### Quality — should fix

- [ ] Title is not centered (`text-anchor="middle"` at `x=960` for 1920-wide SVG)
- [ ] Inconsistent spacing between similar elements (e.g., boxes in a row have different gaps)
- [ ] Arrows have no labels when the relationship needs explanation
- [ ] Low contrast (light text on light background, or dark text on dark)
- [ ] Missing phase labels or section groupings when the diagram has distinct phases
- [ ] The diagram feels empty — add icons, sub-labels, or connecting annotations

**How to critique:** parse the coordinates of every rect/text/image element, compute their bounding boxes `(x, y, x+width, y+height)`, and check each pair for intersection. Verify text position is inside its parent rect.

---

## Phase 3: Run the Generation Script

Once the SVG passes critique, run:

```bash
python3 ~/.claude/skills/diagram/generate.py diagram_blueprint.svg \
  [--style color|mono] \
  [--output path/to/output.png] \
  [--no-images] \
  [--svg] \
  [--aspect-ratio 16:9|4:3|1:1|9:16] \
  [--credits "text"] \
  [--prompt "extra prompt text"] \
  [--reference-folder path/to/folder]
```

Pass through any flags the user provided. Default output is `diagram.png` in the current directory.

### What the script does

1. Parses image placeholders (`data-search` attributes)
2. Searches Tavily for each placeholder and downloads the best match
3. If `GEMINI_API_KEY` is set and reference images were found:
   - Uses Gemini Flash to build an enhanced Imagen prompt from the SVG + reference images
   - Calls Imagen 3 (`imagen-3.0-generate-002`) to generate the final PNG
4. If no `GEMINI_API_KEY` or Imagen fails:
   - Falls back to rendering the SVG directly using `cairosvg`
5. Outputs the PNG path to stdout

### Required environment variables

```bash
export GEMINI_API_KEY="your-key"    # get from aistudio.google.com (used for Gemini Flash prompt building)
export IMAGEN_API_KEY="your-key"    # separate Imagen API key (falls back to GEMINI_API_KEY if not set)
export TAVILY_API_KEY="your-key"    # get from tavily.com (optional, for image search)
```

If keys are missing, advise the user to set them. The script will still work without them using the cairosvg fallback (SVG→PNG direct render).

### Installing dependencies

```bash
pip install requests cairosvg
```

---

## Phase 4: Report Results

After the script completes, tell the user:

1. The output file path (e.g., `diagram.png`)
2. The visual style used
3. Whether Imagen 3 or cairosvg was used for generation
4. How many reference images were fetched (if any)
5. Any issues encountered and how they were resolved

If the user wants changes, ask which elements to adjust, update the SVG blueprint, re-run the critique, and regenerate.

---

## Examples

```
/diagram How Perplexity AI works
/diagram RAG pipeline architecture --style mono
/diagram Kubernetes cluster overview --aspect-ratio 1:1 --output k8s.png
/diagram AI agent workflow --no-images --credits "@yourusername"
/diagram Startup funding stages --style mono --aspect-ratio 4:3
```

```

---
```
