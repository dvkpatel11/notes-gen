## `.claude/skills/diagram/generate.py`
#!/usr/bin/env python3
"""
Diagram generation script for Claude Code /diagram skill.
Converts SVG blueprints to PNG images using Gemini Imagen 3.

Usage: python3 generate.py <svg_file> [options]

Environment variables:
  GEMINI_API_KEY  - Required for Imagen 3 generation
  TAVILY_API_KEY  - Optional, enables reference image search
"""

import argparse
import base64
import json
import os
import re
import sys
import tempfile
from pathlib import Path

try:
    import requests
except ImportError:
    print(
        "[error] 'requests' package not found. Run: pip install requests",
        file=sys.stderr,
    )
    sys.exit(1)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
# IMAGEN_API_KEY lets you use a separate key for Imagen (falls back to GEMINI_API_KEY)
IMAGEN_API_KEY = os.environ.get("IMAGEN_API_KEY") or GEMINI_API_KEY
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY")
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


# ── Image Search ───────────────────────────────────────────────────────────────


def search_images_tavily(query: str) -> list:
    """Search for images via Tavily. Returns list of image URLs."""
    if not TAVILY_API_KEY:
        return []
    try:
        r = requests.post(
            "https://api.tavily.com/search",
            json={
                "api_key": TAVILY_API_KEY,
                "query": query,
                "search_depth": "basic",
                "include_images": True,
                "max_results": 5,
            },
            timeout=15,
        )
        r.raise_for_status()
        images = r.json().get("images", [])
        # Prefer PNG/JPG/WebP over other formats
        scored = []
        for url in images:
            if not url:
                continue
            lo = url.lower()
            score = (
                2
                if any(lo.endswith(e) for e in (".png", ".jpg", ".jpeg", ".webp"))
                else 1
            )
            scored.append((score, url))
        scored.sort(reverse=True)
        return [u for _, u in scored[:5]]
    except Exception as e:
        print(f"[warn] Tavily search failed for '{query}': {e}", file=sys.stderr)
        return []


def download_as_b64(url):
    """Download URL and return (base64_str, mime_type) or None."""
    try:
        r = requests.get(
            url,
            timeout=15,
            headers={"User-Agent": "Mozilla/5.0 (compatible; diagram-gen/1.0)"},
            allow_redirects=True,
        )
        r.raise_for_status()
        ct = r.headers.get("content-type", "image/png").split(";")[0].strip()
        if not ct.startswith("image/"):
            return None
        return base64.b64encode(r.content).decode(), ct
    except Exception as e:
        print(f"[warn] Download failed ({url[:80]}): {e}", file=sys.stderr)
        return None


# ── SVG Parsing ────────────────────────────────────────────────────────────────


def parse_image_placeholders(svg):
    """
    Find <image> elements with data-search attribute.
    Format: <image data-search="query text" id="myid" x="0" y="0" width="80" height="80" href="data:,"/>
    Returns list of placeholder dicts.
    """
    pattern = re.compile(
        r'<image\b([^>]*?)data-search=["\']([^"\']+)["\']([^>]*?)(?:/>|>\s*</image>)',
        re.DOTALL | re.IGNORECASE,
    )

    def get_attr(name, text, default="0"):
        m = re.search(rf'\b{re.escape(name)}=["\']([^"\']+)["\']', text)
        return m.group(1) if m else default

    placeholders = []
    for m in pattern.finditer(svg):
        before, query, after = m.group(1), m.group(2), m.group(3)
        all_attrs = before + after
        placeholders.append(
            {
                "full_match": m.group(0),
                "search_query": query.strip(),
                "id": get_attr("id", all_attrs, f"img_{len(placeholders)}"),
                "x": get_attr("x", all_attrs, "0"),
                "y": get_attr("y", all_attrs, "0"),
                "width": get_attr("width", all_attrs, "80"),
                "height": get_attr("height", all_attrs, "80"),
            }
        )
    return placeholders


def embed_images(svg, images):
    """Replace placeholder href with embedded base64 image data URIs."""
    for img in images:
        if not img.get("b64"):
            continue
        data_uri = f"data:{img['mime']};base64,{img['b64']}"
        tag = img["full_match"]
        # Replace existing placeholder href
        new_tag = re.sub(r'\bhref=["\']data:,["\']', f'href="{data_uri}"', tag)
        # If no href was present, inject one before the closing />
        if new_tag == tag:
            new_tag = re.sub(r"\s*/>", f' href="{data_uri}"/>', new_tag, count=1)
        svg = svg.replace(tag, new_tag, 1)
    return svg


def fetch_reference_images(placeholders, no_images=False, reference_folder=None):
    """Fetch reference images for all placeholders. Returns enriched list."""
    results = []
    for ph in placeholders:
        b64, mime = None, None

        # 1. Local reference folder takes priority
        if reference_folder:
            folder = Path(reference_folder)
            for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                candidate = folder / (ph["id"] + ext)
                if candidate.exists():
                    raw = candidate.read_bytes()
                    b64 = base64.b64encode(raw).decode()
                    mime = f"image/{ext.lstrip('.')}"
                    print(
                        f"[info] Local image for '{ph['search_query']}': {candidate}",
                        file=sys.stderr,
                    )
                    break

        # 2. Tavily image search
        if not b64 and not no_images:
            urls = search_images_tavily(ph["search_query"])
            for url in urls:
                result = download_as_b64(url)
                if result:
                    b64, mime = result
                    print(
                        f"[info] Found image for '{ph['search_query']}'",
                        file=sys.stderr,
                    )
                    break
            if not b64:
                print(
                    f"[warn] No image found for '{ph['search_query']}'", file=sys.stderr
                )

        results.append({**ph, "b64": b64, "mime": mime})
    return results


# ── Prompt Building ────────────────────────────────────────────────────────────


def _extract_svg_texts(svg):
    texts = re.findall(r"<(?:text|tspan)[^>]*>([^<]+)</(?:text|tspan)>", svg)
    seen, unique = set(), []
    for t in texts:
        t = t.strip()
        if t and len(t) > 1 and t not in seen:
            seen.add(t)
            unique.append(t)
    return unique


def build_prompt_simple(svg, style, extra, credits):
    """Build Imagen prompt from SVG content without using Gemini Flash."""
    texts = _extract_svg_texts(svg)
    title_m = re.search(r"<title[^>]*>([^<]+)</title>", svg, re.IGNORECASE)
    title = title_m.group(1).strip() if title_m else (texts[0] if texts else "Diagram")

    if style == "color":
        style_desc = (
            "vibrant professional infographic with a deep dark background (navy/indigo gradient), "
            "colorful glowing boxes in blues, purples, and teals with bright accent borders, "
            "crisp white text with clear hierarchy, smooth directional arrows, "
            "modern sans-serif typography, subtle neon glow effects, "
            "high-quality tech diagram aesthetic suitable for a blog or presentation"
        )
    else:
        style_desc = (
            "clean professional diagram on white background, "
            "black and dark gray elements with crisp borders, "
            "minimal flat design, no colors, high-contrast black text on white, "
            "print-ready quality, clear sans-serif typography"
        )

    elements = ", ".join(texts[:12]) if texts else ""
    parts = [
        f"Create a high-quality {style_desc}.",
        f"The diagram is titled '{title}'."
        + (f" Key elements: {elements}." if elements else ""),
        "All elements are clearly legible, well-spaced with zero overlapping, organized with a clear visual hierarchy.",
        "Professional presentation quality.",
    ]
    if credits:
        parts.append(
            f"Add small credits text '{credits}' at the bottom center of the image."
        )
    if extra:
        parts.append(extra)
    return " ".join(parts)


def build_prompt_with_gemini(svg, reference_images, style, extra, credits):
    """Use Gemini Flash multimodal to build a richer Imagen prompt from SVG + reference images."""
    if not GEMINI_API_KEY:
        return build_prompt_simple(svg, style, extra, credits)

    valid_refs = [r for r in reference_images if r.get("b64")]
    if not valid_refs:
        return build_prompt_simple(svg, style, extra, credits)

    style_label = (
        "vibrant colorful professional tech infographic"
        if style == "color"
        else "clean monochrome diagram"
    )
    parts = []

    for ref in valid_refs[:4]:
        parts.append({"inline_data": {"mime_type": ref["mime"], "data": ref["b64"]}})

    credits_note = (
        f'\n5. Include small credits text "{credits}" at the bottom.' if credits else ""
    )
    parts.append(
        {
            "text": f"""You are an expert at writing Imagen 3 image generation prompts.

I have an SVG blueprint for a diagram and reference images (logos/icons to include).
Write a single Imagen 3 prompt (3-5 sentences) to generate a {style_label}.

SVG Blueprint (excerpt):
```
{svg[:4000]}
```

Requirements for the prompt:
1. Describe the exact visual style ({style_label}) with specific colors and design language
2. Describe the diagram layout and key labeled elements from the SVG
3. Reference the appearance of any logos/icons from the provided reference images
4. Emphasize legibility, no overlapping elements, clean spacing{credits_note}

Return ONLY the Imagen prompt text. No explanation, no markdown, no quotes."""
        }
    )

    try:
        url = f"{GEMINI_BASE}/models/gemini-2.0-flash:generateContent?key={GEMINI_API_KEY}"
        body = {
            "contents": [{"parts": parts}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 600},
        }
        r = requests.post(url, json=body, timeout=30)
        r.raise_for_status()
        prompt = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        if extra:
            prompt += " " + extra
        print(f"[info] Gemini Flash prompt: {prompt[:120]}...", file=sys.stderr)
        return prompt
    except Exception as e:
        print(
            f"[warn] Gemini Flash prompt building failed: {e} — using simple prompt",
            file=sys.stderr,
        )
        return build_prompt_simple(svg, style, extra, credits)


# ── Imagen 3 Generation ────────────────────────────────────────────────────────


def generate_imagen(prompt, aspect_ratio, output_path):
    """Call Gemini Imagen 3 and save PNG. Returns True on success."""
    if not IMAGEN_API_KEY:
        print(
            "[error] No Imagen API key. Set IMAGEN_API_KEY or GEMINI_API_KEY.",
            file=sys.stderr,
        )
        return False

    valid_ratios = {"16:9", "4:3", "1:1", "9:16"}
    ar = aspect_ratio if aspect_ratio in valid_ratios else "16:9"

    url = f"{GEMINI_BASE}/models/imagen-3.0-generate-002:predict?key={IMAGEN_API_KEY}"
    body = {
        "instances": [{"prompt": prompt}],
        "parameters": {
            "sampleCount": 1,
            "aspectRatio": ar,
            "safetySetting": "block_only_high",
        },
    }

    try:
        print(f"[info] Calling Imagen 3 (aspect_ratio={ar})...", file=sys.stderr)
        r = requests.post(url, json=body, timeout=120)
        r.raise_for_status()
        data = r.json()

        predictions = data.get("predictions", [])
        if not predictions:
            print(
                f"[error] Imagen returned no predictions: {json.dumps(data)[:400]}",
                file=sys.stderr,
            )
            return False

        img_b64 = predictions[0].get("bytesBase64Encoded")
        if not img_b64:
            print(
                f"[error] No image bytes in response: {predictions[0]}", file=sys.stderr
            )
            return False

        Path(output_path).write_bytes(base64.b64decode(img_b64))
        print(f"[success] Imagen 3 saved: {output_path}", file=sys.stderr)
        return True

    except requests.HTTPError as e:
        body_text = e.response.text[:500] if e.response is not None else "no response"
        print(
            f"[error] Imagen API HTTP {e.response.status_code}: {body_text}",
            file=sys.stderr,
        )
        return False
    except Exception as e:
        print(f"[error] Imagen generation failed: {e}", file=sys.stderr)
        return False


# ── SVG → PNG Fallback ─────────────────────────────────────────────────────────


def svg_to_png_fallback(svg_content, output_path):
    """Render SVG to PNG using cairosvg. Returns True on success."""
    try:
        import cairosvg

        with tempfile.NamedTemporaryFile(
            suffix=".svg", mode="w", delete=False, encoding="utf-8"
        ) as f:
            f.write(svg_content)
            tmp = f.name
        try:
            cairosvg.svg2png(url=tmp, write_to=output_path, scale=2.0)
            print(f"[success] SVG rendered to PNG: {output_path}", file=sys.stderr)
            return True
        finally:
            Path(tmp).unlink(missing_ok=True)
    except ImportError:
        print(
            "[warn] cairosvg not installed. Run: pip install cairosvg", file=sys.stderr
        )
        return False
    except Exception as e:
        print(f"[error] cairosvg render failed: {e}", file=sys.stderr)
        return False


# ── Main ───────────────────────────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(
        description="Generate diagram PNG from SVG blueprint using Gemini Imagen 3",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Environment variables:
  GEMINI_API_KEY   Gemini API key (required for Imagen 3)
  TAVILY_API_KEY   Tavily API key (for image placeholder search)

Examples:
  python3 generate.py diagram_blueprint.svg
  python3 generate.py diagram_blueprint.svg --style mono --output arch.png
  python3 generate.py diagram_blueprint.svg --no-images --aspect-ratio 1:1
  python3 generate.py diagram_blueprint.svg --svg
  python3 generate.py diagram_blueprint.svg --credits "@yourhandle"
        """.strip(),
    )
    parser.add_argument("svg_file", help="Path to SVG blueprint")
    parser.add_argument("--output", "-o", default=None, help="Output file path")
    parser.add_argument(
        "--style",
        choices=["color", "mono"],
        default="color",
        help="Visual style (default: color)",
    )
    parser.add_argument(
        "--no-images", action="store_true", help="Skip Tavily image search"
    )
    parser.add_argument(
        "--aspect-ratio", default="16:9", choices=["16:9", "4:3", "1:1", "9:16"]
    )
    parser.add_argument("--reference-folder", help="Folder with local reference images")
    parser.add_argument("--prompt", help="Extra text appended to the Imagen prompt")
    parser.add_argument(
        "--svg",
        action="store_true",
        help="Embed images and output SVG only (no Imagen)",
    )
    parser.add_argument("--credits", help="Credits text to include in diagram")
    args = parser.parse_args()

    svg_path = Path(args.svg_file).resolve()
    if not svg_path.exists():
        print(f"[error] SVG not found: {svg_path}", file=sys.stderr)
        sys.exit(1)

    svg_content = svg_path.read_text(encoding="utf-8")

    # Resolve output path
    if args.output:
        output_path = args.output
    elif args.svg:
        output_path = (
            str(svg_path.with_stem(svg_path.stem + "_out"))
            if svg_path.suffix == ".svg"
            else str(svg_path)
        )
    else:
        output_path = str(svg_path.with_suffix(".png"))

    print(f"[info] Input:  {svg_path}", file=sys.stderr)
    print(f"[info] Output: {output_path}", file=sys.stderr)
    print(f"[info] Style:  {args.style}", file=sys.stderr)

    # Parse and fetch reference images
    placeholders = parse_image_placeholders(svg_content)
    if placeholders:
        print(
            f"[info] Image placeholders: {[p['search_query'] for p in placeholders]}",
            file=sys.stderr,
        )

    reference_images = []
    if placeholders:
        reference_images = fetch_reference_images(
            placeholders,
            no_images=args.no_images,
            reference_folder=args.reference_folder,
        )
        fetched = sum(1 for r in reference_images if r.get("b64"))
        print(
            f"[info] Reference images fetched: {fetched}/{len(placeholders)}",
            file=sys.stderr,
        )

    # ── SVG-only output mode ──
    if args.svg:
        if reference_images:
            svg_content = embed_images(svg_content, reference_images)
        Path(output_path).write_text(svg_content, encoding="utf-8")
        print(f"[success] SVG saved: {output_path}", file=sys.stderr)
        print(output_path)
        return

    # ── Imagen generation mode ──
    has_refs = any(r.get("b64") for r in reference_images)
    if GEMINI_API_KEY and has_refs:
        prompt = build_prompt_with_gemini(
            svg_content, reference_images, args.style, args.prompt, args.credits
        )
    else:
        prompt = build_prompt_simple(svg_content, args.style, args.prompt, args.credits)

    print(f"[info] Prompt ({len(prompt)} chars): {prompt[:160]}...", file=sys.stderr)

    if GEMINI_API_KEY:
        if generate_imagen(prompt, args.aspect_ratio, output_path):
            print(output_path)
            return
        print("[warn] Imagen 3 failed — falling back to SVG render.", file=sys.stderr)
    else:
        print(
            "[warn] GEMINI_API_KEY not set — falling back to SVG render.",
            file=sys.stderr,
        )

    # Fallback: cairosvg
    if reference_images:
        svg_content = embed_images(svg_content, reference_images)

    if svg_to_png_fallback(svg_content, output_path):
        print(output_path)
    else:
        print("[error] All generation methods failed.", file=sys.stderr)
        print(
            "[hint] Set GEMINI_API_KEY for Imagen 3, or: pip install cairosvg",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
