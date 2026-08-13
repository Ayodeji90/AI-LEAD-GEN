import asyncio
from playwright.async_api import async_playwright
from bs4 import BeautifulSoup

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto('https://www.finsmes.com', wait_until='domcontentloaded')
        html = await page.content()
        soup = BeautifulSoup(html, 'html.parser')
        
        print("--- LINKS ---")
        links = []
        for a in soup.select('a[href]'):
            href = a.get('href')
            if "/20" in href:
                links.append(href)
        print(list(set(links))[:10])
        
        print("--- CLASSES ---")
        articles = soup.find_all('article')
        print(f"Found {len(articles)} <article> tags")
        if articles:
            print("First article classes:", articles[0].get('class'))
            
        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
