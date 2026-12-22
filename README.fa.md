<div dir="rtl">

# RaushPBX

[English](README.md) · **فارسی**

RaushPBX یک مرکز تلفن IP متن‌باز بر پایه **Asterisk 24 LTS** است که با Docker بسته‌بندی شده است.

> وضعیت: **فاز ۰ — هسته**. Asterisk 24 ساخته‌شده از سورس، دو داخلی تستی، تماس داخلی و تست اکو.

## امکانات (فاز ۰)

- Asterisk نسخه 24.0.0 LTS ساخته‌شده از سورس در ایمیج Docker
- PJSIP روی UDP 5060 و RTP روی 10000 تا 10999
- داخلی‌ها (1000 تا 1999) از راه API مدیریت می‌شوند، رمز SIP رمزنگاری‌شده ذخیره می‌شود و بدون راه‌اندازی دوباره روی Asterisk اعمال می‌شود
- تست اکو روی `600`
- همه رمزها در فایل `.env` (هرگز در Git ثبت نمی‌شود)

## ساختار پوشه‌ها

| مسیر | کاربرد |
|---|---|
| `backend/` | سرویس API (برنامه‌ریزی‌شده) |
| `frontend/` | رابط وب (React، ترجمه en/fa با راست‌به‌چپ، پوسته روشن/تیره) |
| `asterisk/` | Dockerfile و قالب‌های پیکربندی Asterisk |
| `templates/trunks/` | قالب‌های ترانک SIP سرویس‌دهنده‌ها |
| `deploy/` | Docker Compose، فایروال و اسکریپت‌های استقرار |
| `docs/` | مستندات |
| `tests/` | تست‌ها |

## شروع سریع

```bash
cp .env.example .env
./deploy/gen-secrets.sh        # رمزهای تصادفی را در .env می‌نویسد
sudo deploy/prepare-host.sh    # پوشه‌های داده
docker compose -f deploy/docker-compose.yml --env-file .env up -d --build
docker exec rpbx_api rpbx-admin create-user admin --role admin          # رمز را چاپ می‌کند
docker exec rpbx_api rpbx-admin create-extension 1001 --name "Test 1001" # رمز SIP را چاپ می‌کند
sudo deploy/firewall/install.sh 172.30.20.0/24   # SIP و RTP فقط از شبکه داخلی
```

سافت‌فون را با IP سرور، پورت `5060/UDP`، شماره داخلی به‌عنوان نام کاربری و رمز SIP آن ثبت کنید. برای تست اکو `600` و برای تماس، شماره داخلی دیگر را بگیرید.

پنل را از راه تونل SSH باز کنید: `ssh -L 8480:127.0.0.1:8480 <server>` و بعد `http://127.0.0.1:8480`.

## امنیت

SIP و RTP فقط باید از شبکه داخلی (LAN) در دسترس باشند. پوشه `deploy/firewall/` را ببینید.

## چندزبانگی

همه متن‌های رابط کاربری کلید ترجمه دارند. زبان‌های فعلی: انگلیسی (`en`) و فارسی (`fa`).

## مجوز

GNU General Public License نسخه ۳ — فایل [LICENSE](LICENSE) را ببینید.

</div>
