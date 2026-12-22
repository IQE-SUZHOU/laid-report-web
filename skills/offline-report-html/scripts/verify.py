#!/usr/bin/env python3
"""Optional acceptance script: uses a real browser to verify interactions,
zero external requests, and readability with JavaScript disabled.

Requires playwright (pip install playwright) and a local Chromium:
    python3 scripts/verify.py report.html
    python3 scripts/verify.py report.html --chromium /usr/bin/chromium
    python3 scripts/verify.py report.html --pdf out.pdf

If playwright is not installed, the script skips and returns 0 without
blocking the build.
"""
from __future__ import annotations

import argparse
from pathlib import Path


def _column_numbers(table, selector: str) -> list[float]:
    values = []
    for text in table.locator(f"tbody tr {selector}").all_inner_texts():
        values.append(float(text.strip().replace(",", "")))
    return values


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("html")
    ap.add_argument("--chromium", default="", help="Path to Chromium executable (default: playwright's bundled browser)")
    ap.add_argument("--pdf", default="", help="Also export a PDF to this path")
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("! playwright is not installed; skipping browser verification (pip install playwright)")
        return 0

    url = Path(args.html).resolve().as_uri()
    fails: list[str] = []

    def check(cond: bool, msg: str) -> None:
        print(("PASS  " if cond else "FAIL  ") + msg)
        if not cond:
            fails.append(msg)

    with sync_playwright() as p:
        launch_args = {"args": ["--no-sandbox"]}
        if args.chromium:
            launch_args["executable_path"] = args.chromium
        browser = p.chromium.launch(**launch_args)

        # 1) JavaScript disabled: body and tables must still be present
        #    (the baseline for "content baked into the DOM")
        nojs_ctx = browser.new_context(java_script_enabled=False, viewport={"width": 1200, "height": 1000})
        nojs_page = nojs_ctx.new_page()
        nojs_page.goto(url, wait_until="load")
        nojs_rows = nojs_page.locator("#issue-table tbody tr").count()
        nojs_empty = nojs_page.locator(".empty.show").count()
        check(nojs_rows > 0 or nojs_empty > 0,
              f"List section fully readable with JS disabled ({nojs_rows} rows"
              + (", empty state visible)" if nojs_empty else ")"))
        if nojs_page.locator("#failed-table").count() > 0:
            nojs_failed = nojs_page.locator("#failed-table tbody tr").count()
            check(nojs_failed > 0 or nojs_page.locator(".empty.show").count() > 0,
                  f"Failed cases readable with JS disabled ({nojs_failed} rows)")
        else:
            check(True, "No failed-cases detail table in this report (schema 1.1)")
        banner = nojs_page.locator(".banner")
        check(banner.count() > 0 and banner.first.inner_text().strip() != "",
              "Promotion conclusion still visible with JS disabled")
        nojs_ctx.close()

        # 2) JavaScript enabled: interactions and offline behavior
        page = browser.new_page(viewport={"width": 1200, "height": 1000})
        console: list[tuple[str, str]] = []
        requests: list[str] = []
        page.on("console", lambda m: console.append((m.type, m.text)))
        page.on("pageerror", lambda e: console.append(("pageerror", str(e))))
        page.on("request", lambda r: requests.append(r.url))
        page.goto(url, wait_until="load")

        check(not console, f"No console errors / CSP violations {console[:3]}")
        check(len(requests) == 1 and requests[0].startswith("file://"),
              f"Zero external requests; only the page itself loads {requests[:3]}")

        table = page.locator("#issue-table")
        if table.count():
            total = table.locator("tbody tr").count()
            count = page.locator("#count")
            check(total > 0, f"{total} open issues")
            check(count.inner_text() == f"Showing {total} / {total}", f"Initial count {count.inner_text()}")

            first_key = table.locator("tbody tr").first.locator("td.key-cell").inner_text().strip()
            page.fill("#q", first_key)
            shown = table.locator("tbody tr:not([hidden])").count()
            expected = 1 if total > 1 else total
            check(shown == expected, f"Search for key \"{first_key}\" matched {shown} row(s)")

            page.fill("#q", "")
            prio_sel = page.locator("#priority")
            prio_val = prio_sel.evaluate(
                "el => { for (const o of el.options) { if (o.value) return o.value; } return ''; }"
            )
            if prio_val:
                expected = table.locator(f'tbody tr[data-priority="{prio_val}"]').count()
                prio_sel.select_option(prio_val)
                shown = table.locator("tbody tr:not([hidden])").count()
                check(
                    shown == expected and (shown < total or expected == total),
                    f"Filter by priority {prio_val} matched {shown} row(s) (expected {expected})",
                )
                prio_sel.select_option("")

            days_th = table.locator("thead th[data-type=num]").first
            days_th.locator(".sort-btn").click()
            check(days_th.get_attribute("aria-sort") == "descending", "First click on numeric column sorts descending")
            desc = _column_numbers(table, "td.num")
            check(desc == sorted(desc, reverse=True), f"Open Days descending order correct {desc[:3]}...")
            days_th.locator(".sort-btn").click()
            check(days_th.get_attribute("aria-sort") == "ascending", "Second click switches to ascending")
            asc = _column_numbers(table, "td.num")
            check(asc == sorted(asc), f"Open Days ascending order correct {asc[:3]}...")

            reset = page.locator("#reset")
            check(reset.is_visible(), "Reset button visible after sorting")
            reset.click()
            check(count.inner_text() == f"Showing {total} / {total}", f"After clearing filters: {count.inner_text()}")

        if args.pdf:
            page.emulate_media(media="print")
            page.pdf(path=args.pdf, format="A4", print_background=True,
                     margin={"top": "0", "bottom": "0", "left": "0", "right": "0"})
            print(f"✓ Exported PDF: {args.pdf}")
        browser.close()

    print("\n" + ("All checks passed" if not fails else f"{len(fails)} check(s) failed"))
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
