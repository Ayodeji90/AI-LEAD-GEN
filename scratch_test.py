import asyncio
from playwright.async_api import async_playwright

async def run():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")
        await page.goto("https://www.finsmes.com/")
        await page.wait_for_timeout(3000)
        html = await page.content()
        with open("finsmes_test.html", "w", encoding="utf-8") as f:
            f.write(html)
        await browser.close()
        print("Done. Saved to finsmes_test.html")

asyncio.run(run())
