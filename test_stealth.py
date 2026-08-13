import asyncio
from playwright.async_api import async_playwright
from playwright_stealth import stealth

async def run():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")
        await stealth(page)
        print("Navigating to finsmes...")
        await page.goto("https://www.finsmes.com/")
        await page.wait_for_timeout(3000)
        
        # Check title to see if it's "Just a moment..."
        title = await page.title()
        print(f"Page title: {title}")
        if "Just a moment" in title:
            print("Still getting Cloudflare challenge. Waiting 10s...")
            await page.wait_for_timeout(10000)
            title = await page.title()
            print(f"Page title after 10s: {title}")
        
        await browser.close()

asyncio.run(run())
