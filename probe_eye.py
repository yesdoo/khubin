import asyncio, pathlib
from playwright.async_api import async_playwright
ways = {"as it was": "", "color-scheme": "input{color-scheme:dark}", "filter": "input::-ms-reveal{filter:invert(1)}"}
html = "".join(f"<p style='color:#aaa'>{n}</p><div id=d{i}><style>#d{i} {c or 'x{}'}</style><input type=password style='width:400px;height:32px;background:none;border:1px solid #555;color:#eee;font-size:16px'></div>" for i, (n, c) in enumerate(ways.items()))
async def main():
    pathlib.Path("out").mkdir(exist_ok=True)
    async with async_playwright() as p:
        b = await p.chromium.launch(channel="msedge", headless=False)
        g = await b.new_page(viewport={"width": 500, "height": 300})
        await g.set_content("<body style='background:#12151C'>" + html)
        for i in range(3):
            await g.locator("input").nth(i).click(); await g.keyboard.type("sk-test")
            await g.locator(f"#d{i}").screenshot(path=f"out/eye-{i}.png")
        await b.close()
asyncio.run(main())
