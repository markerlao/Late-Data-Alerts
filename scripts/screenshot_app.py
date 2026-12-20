import argparse

from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8501")
    parser.add_argument("--out", default="docs/img/board.png")
    args = parser.parse_args()

    with sync_playwright() as p:
        browser = p.chromium.launch()
        # streamlit scrolls inside its own container, so a tall window instead of full_page
        page = browser.new_page(viewport={"width": 1400, "height": 2600})
        page.goto(args.url)
        page.get_by_text("Alert queue").first.wait_for(state="visible", timeout=60000)
        # tables draw a moment after the text shows up
        page.wait_for_timeout(3000)
        page.screenshot(path=args.out)
        browser.close()
    print(f"saved {args.out}")


if __name__ == "__main__":
    main()
