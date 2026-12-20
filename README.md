# ✨ Pixel Alchemy — AI Photo Studio

A fast, lightweight, 100% local AI Photo Studio built with **Streamlit**, **rembg**, **Pillow**, and **SQLite**. Remove backgrounds cleanly with alpha matting, swap in custom solid colors, and export in multiple formats—all without relying on paid external APIs.

---

## 🚀 Features

- **Secure Authentication:** Built-in Login & Sign Up system powered by **SQLite** with salted password hashing.
- **Dual AI Segmentation Modes:**
  - **Portrait / People** (`u2net_human_seg`) — Preserves hair strands, shoulders, and clothing edges naturally.
  - **Objects / General** (`u2net`) — Ideal for products, icons, and isolated subjects.
- **Refined Cutout Quality:** Uses **Alpha Matting** and subtle **anti-aliasing edge feathering** for smooth, studio-grade edges.
- **Instant Background Color Customization:** Switch seamlessly between **Transparent**, **Passport Blue** (`#2B6CB0`), **White** (`#FFFFFF`), **Light Gray** (`#E2E8F0`), **Dark Navy** (`#1A365D`), or any **Custom Color** via an interactive color picker—without re-running the AI model.
- **Optimized Local Performance:** Smart image resizing (capped at 800px max dimension) combined with `@st.cache_resource(show_spinner=False)` and `st.session_state` cutout caching for instant live edits.
- **Multi-Format Export:** Download your finished images as **PNG**, **JPG**, or **WEBP** (with automatic white background fill for JPG exports).

---

## 🛠️ Tech Stack

- **Frontend / UI:** [Streamlit](https://streamlit.io/)
- **AI Background Removal:** [rembg](https://github.com/danielgatis/rembg) (`u2net_human_seg` & `u2net`)
- **Image Processing:** [Pillow (PIL)](https://python-pillow.org/)
- **Authentication & Storage:** SQLite3 + Salted Password Hashing (`hashlib`)

---

## 📦 Local Setup & Installation

1. **Clone the repository:**
   ```bash
   git clone [https://github.com/s2025266012-cmd/pixel-alchemy.git](https://github.com/s2025266012-cmd/pixel-alchemy.git)
   cd pixel-alchemy