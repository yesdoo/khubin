"""Pages for test_win_names.py: short, a heap of plain boxes, and one with 8,000 lines."""
_PAGE = """<!doctype html><meta charset=utf-8><title>Khubin {title}</title><h1>Order</h1>
<label>Name <input id=n value="Somchai"></label><label>Password <input type=password value=hunter2></label>
<label><input type=checkbox checked> I agree</label><div role=checkbox tabindex=0 aria-checked=false>Delete account</div>
<button aria-pressed=true>Bold</button><button role=switch aria-checked=true>Wi-Fi</button><select aria-label=Size><option>One<option>Two</select>
<input type=range value=40 aria-label=Volume><a href="#x">A link</a>
<button onclick="document.title='clicked'">ส่งใบเสนอราคา</button>{more}"""
PAGES = {name: _PAGE.replace("{title}", name).replace("{more}", more) for name, more in {
    "small": "<ul><li>one</ul>",
    "boxes": "".join(f"<div><div><div><span>word {i}</span>{f'<a href=#{i}>link {i}</a>' if i % 15 == 0 else ''}</div></div></div>" for i in range(3000)),
    "huge": "<ul>" + "".join(f"<li><a href=#{i}>line {i}</a> <button>Star {i}</button>" for i in range(8000)) + "</ul>",
}.items()}
