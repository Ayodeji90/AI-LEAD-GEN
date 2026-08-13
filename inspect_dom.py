from bs4 import BeautifulSoup
import sys

with open("finsmes_test.html", "r", encoding="utf-8") as f:
    soup = BeautifulSoup(f, "lxml")

print("Checking classic tagDiv selectors:")
print("td_module_wrap:", len(soup.select("div.td_module_wrap")))
print("td-block-span12:", len(soup.select("div.td-block-span12")))
print("article tags:", len(soup.select("article")))
print("wp-block-post:", len(soup.select(".wp-block-post")))
print("post class:", len(soup.select(".post")))

print("\nTop level content classes:")
body = soup.body
if body:
    print("Body classes:", body.get("class"))

# Try to find elements that look like articles
print("\nLinks containing /20 (like /2023/, /2024/ etc):")
links = [a for a in soup.select("a[href]") if "/20" in a.get("href", "") and a.get_text(strip=True)]
for l in links[:5]:
    print("Link:", l.get("href"))
    parent = l.parent
    print("Parent classes:", parent.get("class") if parent else "None")
    if parent and parent.parent:
        print("Grandparent classes:", parent.parent.get("class"))
