<p align="center"><img src="merge/docs/images/banner.png" alt="Arunlab จับคู่ข้อมูล" width="100%"></p>

# Arunlab

ชุดโปรแกรมเดสก์ท็อปภาษาไทยสำหรับงานเอกสารและข้อมูล ทำงานออฟไลน์ทั้งหมด ข้อมูลไม่ออกจากเครื่อง ใช้ได้ทั้ง Windows, Mac ชิป M และ Linux

| โปรแกรม | ใช้ทำอะไร | โฟลเดอร์ | คู่มือ |
|---|---|---|---|
| **Arunlab จับคู่ข้อมูล** (Arunlab Merge) | จับคู่และรวมข้อมูล Excel / CSV สองไฟล์ ปรับ key ให้ตรงกันอัตโนมัติ ใช้แทน VLOOKUP | [`merge/`](merge) | [คู่มือการใช้งาน](merge/docs/MANUAL_TH.md) |
| **Arunlab OCR** | แปลง PDF และรูปสแกนเป็นข้อความภาษาไทย (Word, Excel, ข้อความ) พร้อมเครื่องมือ PDF | โฟลเดอร์หลัก | [README_TH.txt](README_TH.txt) |
| **Arunlab ถอดเสียง** | ถอดเสียงภาษาไทยจากไฟล์เสียงและวิดีโอ เป็น Word / txt / srt / vtt | [`transcribe/`](transcribe) | [README_TH.txt](transcribe/README_TH.txt) |

<p align="center"><img src="merge/docs/images/steps.png" alt="ใช้งาน Arunlab จับคู่ข้อมูล 5 ขั้นตอน" width="100%"></p>

## ดาวน์โหลด

**หน้าเว็บ: https://arthitf.github.io/arunlab/** — ปุ่มดาวน์โหลดรุ่นล่าสุดของทั้ง 3 โปรแกรม

หรือโหลดไฟล์เองที่หน้า **[Releases](https://github.com/arthitf/arunlab/releases)** เลือกไฟล์ตามระบบของเครื่อง:
`_Setup_v….exe` = Windows ตัวติดตั้ง (แนะนำ) · `_win.zip` = Windows ไม่ต้องติดตั้ง · `_mac.dmg` = Mac ชิป M · `_linux_x64.tar.gz` = Linux

ผู้ดูแล: push tag `merge-v<รุ่น>` / `ocr-v<รุ่น>` / `transcribe-v<รุ่น>` แล้ว Actions จะ build ครบ 3 ระบบและออก Release ให้เอง

## โมเดลและเครดิต

- โปรแกรม OCR ตัวตัดคำ และถอดเสียง ใช้โมเดลตระกูล OpenThai ของ iApp Technology ตามสัญญาอนุญาตของแต่ละโมเดล (ดูรายละเอียดใน README ของแต่ละโปรแกรม) "OpenThai" เป็นเครื่องหมายการค้าของ iApp Technology — Arunlab ไม่ได้เป็นผลิตภัณฑ์ของ iApp
- พัฒนาโดย arthit.f (Arthit Fischer) · แจ้งปัญหาที่ [แบบฟอร์มบนเว็บ](https://arthitf.github.io/arunlab/feedback/) หรือ [Issues](https://github.com/arthitf/arunlab/issues) · [นโยบายความเป็นส่วนตัว](https://arthitf.github.io/arunlab/privacy/)
