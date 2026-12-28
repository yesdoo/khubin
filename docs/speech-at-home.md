# ระบบฟังเสียงในคอมพิวเตอร์ของคุณเอง

[English below](#speech-recognition-on-a-computer-of-your-own)

คอมพิวเตอร์อีกเครื่องที่บ้านหรือที่ทำงานช่วยคู่บินแปลงเสียงเป็นข้อความได้ เสียงของคุณจะไม่ออกจากเครือข่ายของคุณ และไม่มีค่าใช้จ่าย

**ไม่จำเป็นต้องทำ** ของคู่บินเองฟังไทยได้ดีอยู่แล้ว และโปรแกรมที่ลงเองแทบทุกตัวฟังไทยไม่ดีไปกว่านั้น เหมาะกับคนที่มีเครื่องแรง ๆ เปิดอยู่แล้วและอยากลอง

## วิธีทำ

บนเครื่องที่จะให้ช่วยฟัง ควรมีการ์ดจอ หรือเป็น Mac ชิป M1 ขึ้นไป

1. เปิดเทอร์มินัล แล้วติดตั้ง [llama.cpp](https://github.com/ggml-org/llama.cpp) บน Windows พิมพ์ `winget install llama.cpp --source winget` บน Mac ที่มี [Homebrew](https://brew.sh) พิมพ์ `brew install llama.cpp`
2. ปิดเทอร์มินัล เปิดใหม่ แล้ววางบรรทัดนี้ ครั้งแรกจะโหลดราว 2.5 GB

   ```
   llama-server -hf ggml-org/Qwen3-ASR-1.7B-GGUF -c 4096 --host 0.0.0.0 --port 8080
   ```

   ถ้า Windows ถามเรื่องเครือข่าย ให้กด “อนุญาต” (Allow) แล้วเปิดหน้าต่างนี้ทิ้งไว้ ถ้าปิด เครื่องนั้นจะเลิกฟัง
3. หาที่อยู่ของเครื่องนั้น เปิดเทอร์มินัลอีกหน้าต่าง บน Windows พิมพ์ `ipconfig` แล้วดูบรรทัด IPv4 Address บน Mac พิมพ์ `ipconfig getifaddr en0` จะได้ตัวเลขแบบ `192.168.1.20`
4. บนเครื่องที่ใช้คู่บิน ไปที่ **⋮ > การตั้งค่า > เสียง > เปลี่ยน > บริการอื่น หรือคอมพิวเตอร์ในวงแลน** ใส่ตัวเลขนั้นตามด้วย `:8080` เช่น `192.168.1.20:8080` แล้วกด **เชื่อมต่อ** ถ้าเป็นเครื่องเดียวกับที่ใช้คู่บิน ไม่ต้องใส่อะไร คู่บินหาเจอเองและมีปุ่มให้กดในหน้านั้น

คู่บินจะให้ลองฟังหนึ่งประโยค แล้วบอกว่าได้ยินว่าอะไรและใช้เวลาเท่าไร วันไหนเครื่องนั้นไม่ตอบ คู่บินจะบอกคุณและฟังเองแทน

**มี Ollama อยู่แล้ว** พิมพ์ `ollama pull gemma4:e4b` (6.6 GB) เปิด “Expose Ollama to the network” ในการตั้งค่าของ Ollama แล้วใส่ที่อยู่แบบ `192.168.1.20:11434`

## ถ้าต่อไม่ได้

- ทั้งสองเครื่องต้องอยู่ในเครือข่ายเดียวกัน และไฟร์วอลล์ของเครื่องที่ช่วยฟังต้องยอมให้เครื่องอื่นเข้า
- ช้าเกินไป: ใช้รุ่นที่เล็กกว่า เปลี่ยน `1.7B` ในบรรทัดข้างบนเป็น `0.6B` แล้วโหลดแค่ 1 GB ส่วน Ollama ใช้ `gemma4:e2b`
- ใช้ Whisper: เลือก large-v3 และต้องมีการ์ดจอ รุ่นที่เล็กกว่านั้นฟังไทยผิดมากกว่าของคู่บินเองสองถึงสี่เท่า
- LM Studio แปลงเสียงเป็นข้อความไม่ได้

## ควรรู้

- เสียงเดินทางในเครือข่ายโดยไม่ได้เข้ารหัส และใครก็ตามในเครือข่ายเดียวกันใช้เครื่องนั้นได้ ทำเฉพาะในเครือข่ายที่คุณไว้ใจ และอย่าเปิดพอร์ตนี้ออกอินเทอร์เน็ต
- ถ้าอยากให้ต้องใช้คีย์ เติม ` --api-key รหัสที่คุณตั้งเอง` ท้ายบรรทัดในข้อ 2 แล้วใส่รหัสเดียวกันในช่องคีย์ของคู่บิน
- เราลองแล้วบน Windows 11, macOS และ Linux แต่ยังไม่ได้ลองกับเครื่องที่มีการ์ดจอ ถ้าติดตรงไหน [บอกเราได้](https://github.com/yesdoo/khubin/discussions)

---

# Speech recognition on a computer of your own

Another computer at home or at work can turn your speech into text for Khubin. Your voice then stays in your own network, and it costs nothing.

**You do not need this.** Khubin's own is good at Thai and English, and hardly any program that you can run yourself hears Thai better. It is for people who have a strong computer running anyway and want to try.

## How to do it

On the computer that is to listen, best with a graphics card, or a Mac with an M1 chip or newer:

1. Open a terminal and install [llama.cpp](https://github.com/ggml-org/llama.cpp): `winget install llama.cpp --source winget` on Windows, `brew install llama.cpp` on a Mac with [Homebrew](https://brew.sh).
2. Close the terminal, open a new one, and paste this line. The first time it fetches about 2.5 GB.

   ```
   llama-server -hf ggml-org/Qwen3-ASR-1.7B-GGUF -c 4096 --host 0.0.0.0 --port 8080
   ```

   If Windows asks about networks, press “Allow”. Leave this window open: when it closes, that computer no longer listens.
3. Find the address of that computer. In another terminal type `ipconfig` on Windows and look for IPv4 Address, or `ipconfig getifaddr en0` on a Mac. It looks like `192.168.1.20`.
4. On the computer with Khubin: **⋮ > Settings > Voice > Change > Another service, or a computer in your network**. Enter that address with `:8080` behind it, for instance `192.168.1.20:8080`, and press **Connect**. If it is the same computer, there is nothing to enter: Khubin finds it, and offers it on that page.

Khubin lets it listen to one sentence, and tells you what it has heard and how long that took. When that computer does not answer one day, Khubin says so and listens by itself.

**You have Ollama already:** type `ollama pull gemma4:e4b` (6.6 GB), switch on "Expose Ollama to the network" in Ollama's settings, and enter an address like `192.168.1.20:11434`.

## If it does not connect

- Both computers have to be in the same network, and the firewall of the one that listens has to let others in.
- It is too slow: take the smaller model, with `0.6B` instead of `1.7B` in the line above. That one fetches 1 GB. With Ollama it is `gemma4:e2b`.
- For Whisper take large-v3, with a graphics card. The smaller ones make two to four times as many mistakes in Thai as Khubin's own.
- LM Studio cannot turn speech into text.

## Good to know

- Your voice travels through the network without encryption, and everybody in it can use that computer. Do this only in a network that you trust, and do not open this port to the internet.
- To ask for a key, add ` --api-key a-word-of-your-own` to the line in step 2, and enter the same word in Khubin's field for the key.
- We have tried this on Windows 11, macOS and Linux, but not yet on a computer with a graphics card. If you get stuck, [tell us](https://github.com/yesdoo/khubin/discussions).
