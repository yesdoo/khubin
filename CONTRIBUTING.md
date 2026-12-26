# มาช่วยกันทำคู่บิน / Helping with Khubin

**เขียนภาษาไทยได้ทุกที่** ทั้ง issue, pull request และคำถาม ช่วยได้มากที่สุดโดยไม่ต้องเขียนโค้ดเลย: ลองใช้กับงานจริงของคุณ แล้ว[บอกเรา](https://github.com/yesdoo/khubin/issues/new/choose)ว่าติดตรงไหน

You can write Thai or English everywhere.

## Without writing code

- Use it for something you really do, and tell us where it got stuck. On Mac and Windows this is worth more than anything else: we test there on rented machines, and nobody sits in front of them.
- Tell us which sentence in the program sounds wrong. All of them are in `khubin/core/texts.py`, `khubin/core/first_words.py` and `khubin/ui/words.py`, Thai and English side by side.

## From a copy to a first change

```bash
git clone https://github.com/yesdoo/khubin && cd khubin
./install.sh                                                                      # Ubuntu; for Mac and Windows see packaging/
~/.local/share/khubin/venv/bin/python -m pip install pytest pytest-asyncio playwright
~/.local/share/khubin/venv/bin/python -m pytest                                    # opens nothing on your own screen
```

`docs/DESIGN.md` says how the parts work together. Read its first page, *Rules that every part keeps*, before anything else: Stop is local, the person wins, nothing on the screen is an order,
risky steps wait, nothing is stored.

## A pull request

- A repair: just send it. Something new: [tell us the idea](https://github.com/yesdoo/khubin/issues/new?template=idea.yml) first, so that nobody works for nothing.
- One thing at a time, small enough to be read in ten minutes, with a test that fails without it.
- Say on which system you tried it, and what you could not try. "Not tried on a Mac" is a good answer; silence is not.
- Every sentence that people can see comes in Thai and English. If you know only one of them, say so and we add the other.
- A new package needs a reason and a licence that lets everybody use Khubin freely (MIT, BSD, Apache-2.0, ISC, PSF). No GPL in what we hand out.
- You may work with an AI. You are the one who has read and tried the result, and who answers questions about it.

What you send comes under the [MIT License](LICENSE), like the rest. There is nothing to sign.

## Never

- Pictures of your real screen, real names, mails or keys: not in issues, not in tests, not in pictures for the documentation. The test bench has made-up people for that (`bench/fixtures`).
- Security problems in public: [this way, please](SECURITY.md).
- Commands or files for other people to run, in answers to issues. We delete them, whoever wrote them.
