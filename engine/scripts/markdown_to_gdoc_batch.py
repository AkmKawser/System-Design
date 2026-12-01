#!/usr/bin/env python3
"""
engine/scripts/markdown_to_gdoc_batch.py
Publication-Grade Markdown -> Google Docs Native `mutate batch` Compiler

Eliminates all `import-md` formatting defects:
1. Clean 26pt Title + shaded metadata summary banner (no mashed Setext H2 headings).
2. Strips raw Markdown `#hash` Table of Contents (uses native Google Docs Outline).
3. Strictly left-aligned (`START`), color-hierarchized Headings (H1 #1a73e8 18pt, H2 #1e293b 14pt, H3 #334155 12pt).
4. Explicit non-leaking `rich-text` runs for **bold**, *italic*, `inline code` (Roboto Mono pill), and hyperlinks.
5. Bullet lists & continuous numbered lists without Google Docs' `1., 1., 1.` reset bug.
6. Shaded Callout boxes (`#e8f0fe` / `#fef7e0`) for `>` blockquotes instead of accidental Heading 3 blocks.
7. Bordered 1x1 Code Cards (`#f8fafc` fill, `#cbd5e1` border, `Roboto Mono` 8.5pt) for fenced code blocks.
8. Styled Comparison Tables (`#e8f0fe` header, `#174ea6` bold header text, zebra row striping, `#dadce0` 0.5pt borders, and word-aware proportional column widths summing to 468pt so words never break mid-word).
9. Proportional high-DPI PNG diagrams via GitHub Raw URLs with centered figure captions and zero CENTER alignment leak.
"""

import json
import re
import sys
from pathlib import Path
from urllib.parse import quote
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
GITHUB_RAW_BASE = "https://raw.githubusercontent.com/AkmKawser/System-Design/main"
GITHUB_BLOB_BASE = "https://github.com/AkmKawser/System-Design/blob/main"
PRINTABLE_WIDTH_PT = 468.0  # Standard Letter 612pt - 2 * 72pt margins


def base_run(text: str, *, bold=False, italic=False, code=False, url=None, color=None, size=11.0, bg=None):
    run = {
        "text": text,
        "font_family": "Roboto Mono" if code else "Arial",
        "font_size": 9.5 if code else size,
        "bold": bold,
        "italic": italic,
        "underline": bool(url),
        "text_color": color or ("#1a73e8" if url else ("#0f4761" if code else "#202124")),
        "background_color": bg if bg else ("#f1f5f9" if code else "#ffffff"),
    }
    if url:
        run["url"] = url
    return run


def resolve_url(raw_url: str, md_dir: Path) -> str | None:
    raw_url = raw_url.strip().strip("<>")
    if raw_url.startswith(("http://", "https://")):
        return raw_url
    if raw_url.startswith("#"):
        return None
    target = (md_dir / raw_url).resolve()
    if target.is_relative_to(ROOT_DIR):
        rel = target.relative_to(ROOT_DIR).as_posix()
        encoded = "/".join(quote(seg) for seg in rel.split("/"))
        return f"{GITHUB_BLOB_BASE}/{encoded}"
    return None


def parse_inline_runs(text: str, md_dir: Path, *, default_size=11.0, default_color="#202124", bg_override=None) -> list[dict]:
    """Parses **bold**, *italic*, `code`, and [label](url) into explicit non-leaking runs."""
    pattern = re.compile(
        r"(`[^`]+`)"                        # 1: inline code
        r"|(\*\*[^*]+\*\*)"                 # 2: bold
        r"|(\*[^*]+\*)"                     # 3: italic
        r"|(\[[^\]]+\]\([^)]+\))"           # 4: link
    )
    runs = []
    pos = 0
    for m in pattern.finditer(text):
        if m.start() > pos:
            plain = text[pos:m.start()]
            if plain:
                runs.append(base_run(plain, size=default_size, color=default_color, bg=bg_override))
        token = m.group(0)
        if m.group(1):
            runs.append(base_run(token[1:-1], code=True, bg=bg_override or "#f1f5f9"))
        elif m.group(2):
            inner = token[2:-2]
            # Handle **`code`** or embedded `code` inside bold
            if inner.startswith("`") and inner.endswith("`") and len(inner) > 2 and inner.count("`") == 2:
                runs.append(base_run(inner[1:-1], bold=True, code=True, bg=bg_override or "#f1f5f9"))
            else:
                runs.append(base_run(inner.replace("`", ""), bold=True, size=default_size, color=default_color, bg=bg_override))
        elif m.group(3):
            runs.append(base_run(token[1:-1].replace("`", ""), italic=True, size=default_size, color=default_color, bg=bg_override))
        elif m.group(4):
            lm = re.match(r"\[([^\]]+)\]\(([^)]+)\)", token)
            if lm:
                label, raw_u = lm.group(1), lm.group(2)
                clean_label = re.sub(r"[`*_]", "", label)
                resolved = resolve_url(raw_u, md_dir)
                if resolved:
                    runs.append(base_run(clean_label, url=resolved, bold=True, size=default_size, bg=bg_override))
                else:
                    runs.append(base_run(clean_label, bold=True, size=default_size, color=default_color, bg=bg_override))
        pos = m.end()

    if pos < len(text):
        tail = text[pos:]
        if tail:
            runs.append(base_run(tail, size=default_size, color=default_color, bg=bg_override))

    return runs if runs else [base_run(text, size=default_size, color=default_color, bg=bg_override)]


def clean_cell_text(cell: str) -> tuple[str, bool]:
    """Strips markdown syntax inside table cells and detects if the whole cell was bold."""
    s = cell.strip()
    is_bold = bool(re.match(r"^\*\*[^*]+\*\*$", s))
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    return s.strip(), is_bold


def compute_col_widths(rows: list[list[str]]) -> list[float]:
    """Computes column widths summing to 468pt so long words never wrap mid-word."""
    num_cols = max(len(r) for r in rows)
    min_widths = [54.0] * num_cols
    weights = [1.0] * num_cols

    for r_idx, row in enumerate(rows):
        for c_idx in range(num_cols):
            val = row[c_idx] if c_idx < len(row) else ""
            words = re.findall(r"\S+", val)
            longest_word = max((len(w) for w in words), default=4)
            # Approx 5.6pt per char at 9.5pt Arial + 14pt cell horizontal padding
            word_floor = min(175.0, longest_word * 5.6 + 16.0)
            if r_idx == 0:
                word_floor = min(180.0, longest_word * 6.0 + 18.0)
            min_widths[c_idx] = max(min_widths[c_idx], word_floor)
            weights[c_idx] = max(weights[c_idx], min(320.0, len(val) * 3.2 + 24.0))

    total_min = sum(min_widths)
    if total_min >= PRINTABLE_WIDTH_PT:
        scale = PRINTABLE_WIDTH_PT / total_min
        return [round(w * scale, 1) for w in min_widths]

    spare = PRINTABLE_WIDTH_PT - total_min
    extra_weights = [max(1.0, weights[i] - min_widths[i]) for i in range(num_cols)]
    total_extra = sum(extra_weights)
    widths = [round(min_widths[i] + spare * (extra_weights[i] / total_extra), 1) for i in range(num_cols)]
    # Fix rounding drift on last column
    widths[-1] = round(widths[-1] + (PRINTABLE_WIDTH_PT - sum(widths)), 1)
    return widths


def convert_markdown_to_batch(md_path: Path) -> list[dict]:
    md_path = md_path.resolve()
    md_dir = md_path.parent
    lines = md_path.read_text(encoding="utf-8").splitlines()

    ops: list[dict] = [
        {
            "op": "set-default-style",
            "font_family": "Arial",
            "font_size": 11,
            "text_color": "#202124",
            "line_spacing": 115,
        }
    ]

    i = 0
    n = len(lines)
    skip_toc = False

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Skip empty lines and horizontal rules (headings manage spacing cleanly)
        if not stripped:
            i += 1
            continue

        if re.match(r"^-{3,}$", stripped):
            i += 1
            continue

        # 1. Document H1 Title
        if stripped.startswith("# ") and not stripped.startswith("## "):
            title_text = stripped[2:].strip()
            ops.append({
                "op": "heading",
                "level": "TITLE",
                "text": title_text,
                "font_family": "Arial",
                "font_size": 24,
                "bold": True,
                "text_color": "#111827",
                "alignment": "START",
                "space_above": 0,
                "space_below": 6,
            })
            i += 1
            continue

        # 2. Headings (##, ###, ####)
        hm = re.match(r"^(#{2,4})\s+(.*)$", stripped)
        if hm:
            hashes, h_text = hm.group(1), hm.group(2).strip()
            # Strip markdown formatting from heading text
            h_text_clean = re.sub(r"[`*_]", "", h_text)
            if h_text_clean.lower() == "table of contents":
                skip_toc = True
                i += 1
                continue
            else:
                skip_toc = False

            if len(hashes) == 2:
                ops.append({
                    "op": "heading",
                    "level": "1",
                    "text": h_text_clean,
                    "font_family": "Arial",
                    "font_size": 17,
                    "bold": True,
                    "text_color": "#1a73e8",
                    "alignment": "START",
                    "space_above": 18,
                    "space_below": 6,
                })
            elif len(hashes) == 3:
                ops.append({
                    "op": "heading",
                    "level": "2",
                    "text": h_text_clean,
                    "font_family": "Arial",
                    "font_size": 13.5,
                    "bold": True,
                    "text_color": "#1e293b",
                    "alignment": "START",
                    "space_above": 14,
                    "space_below": 4,
                })
            else:
                ops.append({
                    "op": "heading",
                    "level": "3",
                    "text": h_text_clean,
                    "font_family": "Arial",
                    "font_size": 11.5,
                    "bold": True,
                    "text_color": "#334155",
                    "alignment": "START",
                    "space_above": 10,
                    "space_below": 3,
                })
            i += 1
            continue

        # Skip TOC list lines until next heading
        if skip_toc:
            i += 1
            continue

        # 3. Fenced Code Blocks -> Styled 1x1 Code Card Table
        if stripped.startswith("```"):
            lang = stripped[3:].strip().upper() or "CODE"
            code_lines = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i].rstrip("\r"))
                i += 1
            i += 1  # skip closing ```

            code_body = "\n".join(code_lines).strip("\n")
            if code_body:
                ops.append({
                    "op": "rich-text",
                    "alignment": "START",
                    "space_above": 6,
                    "space_below": 2,
                    "runs": [
                        base_run(f"  {lang} SNIPPET  ", bold=True, code=True, size=8.5, color="#1e3a8a", bg="#dbeafe")
                    ],
                })
                ops.append({
                    "op": "insert-table",
                    "table_data": [[code_body]],
                    "table_header_bold": False,
                    "table_font_family": "Roboto Mono",
                    "table_font_size": 8.5,
                    "table_cell_colors": [["#f8fafc"]],
                    "table_cell_text_colors": [["#0f172a"]],
                    "table_col_widths": [PRINTABLE_WIDTH_PT],
                    "table_border_color": "#cbd5e1",
                    "table_border_width": 0.75,
                })
            continue

        # 4. Blockquotes / Callout Boxes (`> ...`)
        if stripped.startswith(">"):
            quote_lines = []
            while i < n and lines[i].strip().startswith(">"):
                q_line = re.sub(r"^>\s?", "", lines[i].strip()).strip()
                if q_line and "Target Path:" not in q_line:
                    quote_lines.append(q_line)
                i += 1

            if quote_lines:
                # Top metadata banner vs inline callout box
                is_warning = any(k in " ".join(quote_lines).lower() for k in ("invariant", "warning", "critical", "caution", "pitfall"))
                bg_hex = "#fef7e0" if is_warning else "#e8f0fe"
                for q_item in quote_lines:
                    ops.append({
                        "op": "rich-text",
                        "alignment": "START",
                        "paragraph_bg_color": bg_hex,
                        "indent_start": 12,
                        "indent_first_line": 12,
                        "indent_end": 12,
                        "space_above": 4,
                        "space_below": 4,
                        "runs": parse_inline_runs(q_item, md_dir, default_size=10.0, default_color="#202124", bg_override=bg_hex),
                    })
                if len(ops) <= 6:
                    ops.append({"op": "horizontal-rule"})
            continue

        # 5. Standalone Image (`![alt](path)`)
        img_m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if img_m:
            alt_text, rel_img = img_m.group(1).strip(), img_m.group(2).strip()
            local_img = (md_dir / rel_img).resolve()
            if local_img.exists() and local_img.is_relative_to(ROOT_DIR):
                rel_repo = local_img.relative_to(ROOT_DIR).as_posix()
                encoded_repo = "/".join(quote(seg) for seg in rel_repo.split("/"))
                raw_img_url = f"{GITHUB_RAW_BASE}/{encoded_repo}"

                with Image.open(local_img) as im:
                    w_px, h_px = im.size
                # At 2x Retina scale, natural pt width = w_px / 2, capped cleanly at 450pt (and height <= 430pt)
                disp_w = min(450.0, w_px / 2.0)
                disp_h = disp_w * (h_px / w_px)
                if disp_h > 430.0:
                    disp_w = round(430.0 * (w_px / h_px), 1)
                    disp_h = 430.0

                ops.append({
                    "op": "insert-image",
                    "url": raw_img_url,
                    "image_width": round(disp_w, 1),
                    "image_height": round(disp_h, 1),
                })
                ops.append({
                    "op": "append",
                    "text": "",
                    "font_size": 4,
                    "space_above": 0,
                    "space_below": 0,
                })
                clean_caption = re.sub(r"^\d+(\.\d+)*\.?\s*", "", alt_text)
                clean_caption = re.sub(r"(Architecture Diagram)\s+\1", r"\1", clean_caption)
                ops.append({
                    "op": "rich-text",
                    "alignment": "START",
                    "space_above": 2,
                    "space_below": 8,
                    "runs": [
                        base_run(f"Figure: {clean_caption}", italic=True, size=9.0, color="#5f6368")
                    ],
                })
            i += 1
            continue

        # 6. Markdown Tables (`| ... |`)
        if stripped.startswith("|") and stripped.endswith("|"):
            raw_table_lines = []
            while i < n and lines[i].strip().startswith("|"):
                raw_table_lines.append(lines[i].strip())
                i += 1

            parsed_rows: list[list[str]] = []
            bold_matrix: list[list[bool]] = []
            for r_line in raw_table_lines:
                cells = [c.strip() for c in r_line.strip("|").split("|")]
                # Skip separator row | :--- | :--- |
                if all(re.match(r"^:?-{2,}:?$", c) for c in cells if c != ""):
                    continue
                row_vals = []
                row_bolds = []
                for c_idx, c in enumerate(cells):
                    txt, was_bold = clean_cell_text(c)
                    row_vals.append(txt)
                    row_bolds.append(True if (len(parsed_rows) == 0 or c_idx == 0 or was_bold) else False)
                parsed_rows.append(row_vals)
                bold_matrix.append(row_bolds)

            if len(parsed_rows) >= 2:
                num_cols = max(len(r) for r in parsed_rows)
                # Pad any short rows
                for r_idx in range(len(parsed_rows)):
                    while len(parsed_rows[r_idx]) < num_cols:
                        parsed_rows[r_idx].append("")
                        bold_matrix[r_idx].append(False)

                col_widths = compute_col_widths(parsed_rows)
                cell_colors = []
                for r_idx in range(len(parsed_rows)):
                    if r_idx == 0:
                        cell_colors.append(["#e8f0fe"] * num_cols)
                    elif r_idx % 2 == 1:
                        cell_colors.append(["#ffffff"] * num_cols)
                    else:
                        cell_colors.append(["#f8fafc"] * num_cols)

                ops.append({
                    "op": "insert-table",
                    "table_data": parsed_rows,
                    "table_header_bg_color": "#e8f0fe",
                    "table_header_text_color": "#174ea6",
                    "table_header_bold": True,
                    "table_font_family": "Arial",
                    "table_font_size": 9.5,
                    "table_cell_colors": cell_colors,
                    "table_cell_bold": bold_matrix,
                    "table_col_widths": col_widths,
                    "table_border_color": "#dadce0",
                    "table_border_width": 0.5,
                })
                # Breathing space after table
                ops.append({
                    "op": "append",
                    "text": "",
                    "font_size": 6,
                    "space_above": 0,
                    "space_below": 2,
                })
            continue

        # 7. Unordered Bullet Lists (`- ...` or `* ...`)
        bm = re.match(r"^(\s*)[-*]\s+(.*)$", line)
        if bm:
            indent_spaces = len(bm.group(1))
            item_text = bm.group(2).strip()
            if indent_spaces >= 2:
                # Sub-bullet rendered with clean hanging indent & hollow bullet so zero tab-index drift occurs
                runs = [base_run("◦  ", bold=True, color="#5f6368")] + parse_inline_runs(item_text, md_dir)
                ops.append({
                    "op": "rich-text",
                    "alignment": "START",
                    "indent_start": 32,
                    "indent_first_line": 20,
                    "space_above": 1,
                    "space_below": 2,
                    "runs": runs,
                })
            else:
                ops.append({
                    "op": "rich-text",
                    "alignment": "START",
                    "bullet_preset": "BULLET_DISC_CIRCLE_SQUARE",
                    "space_above": 1,
                    "space_below": 3,
                    "runs": parse_inline_runs(item_text, md_dir),
                })
            i += 1
            continue

        # 8. Ordered / Numbered Lists (`1. ...`, `2. ...`) -> Explicit bold number prefix (never resets to 1!)
        nm = re.match(r"^(\s*)(\d+)\.\s+(.*)$", line)
        if nm:
            indent_spaces = len(nm.group(1))
            num_str, item_text = nm.group(2), nm.group(3).strip()
            base_indent = 18 if indent_spaces < 2 else 34
            runs = [base_run(f"{num_str}. ", bold=True, color="#1a73e8")] + parse_inline_runs(item_text, md_dir)
            ops.append({
                "op": "rich-text",
                "alignment": "START",
                "indent_start": base_indent + 14,
                "indent_first_line": base_indent,
                "space_above": 2,
                "space_below": 4,
                "runs": runs,
            })
            i += 1
            continue

        # 9. Standard Prose Paragraph (merge consecutive plain lines)
        para_lines = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith(("#", "```", ">", "|", "!["))
                or re.match(r"^-{3,}$", nxt)
                or re.match(r"^\s*[-*]\s+", lines[i])
                or re.match(r"^\s*\d+\.\s+", lines[i])
            ):
                break
            para_lines.append(nxt)
            i += 1

        full_para = " ".join(para_lines)
        ops.append({
            "op": "rich-text",
            "alignment": "START",
            "space_above": 2,
            "space_below": 6,
            "runs": parse_inline_runs(full_para, md_dir),
        })

    return ops


def main():
    if len(sys.argv) < 3:
        print("Usage: python engine/scripts/markdown_to_gdoc_batch.py <input.md> <output.json>")
        sys.exit(1)

    md_path = Path(sys.argv[1])
    out_json = Path(sys.argv[2])
    ops = convert_markdown_to_batch(md_path)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(ops, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated {len(ops)} native Google Docs batch operations -> {out_json}")


if __name__ == "__main__":
    main()
