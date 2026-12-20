import hashlib
import hmac
import re
import secrets
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path

import streamlit as st
from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError
from rembg import new_session, remove


st.set_page_config(page_title="Pixel Alchemy", page_icon="✦", layout="wide")

DATABASE_PATH = Path(__file__).with_name("users.db")
PASSWORD_ITERATIONS = 310_000
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
SUBJECT_MODELS = {
    "Portrait / People": "u2net_human_seg",
    "Objects / General": "u2net",
}


def initialize_database() -> None:
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    password_salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL
                )
                """
            )


def _password_hash(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )


def create_account(username: str, password: str) -> bool:
    username = username.strip()
    if not USERNAME_PATTERN.fullmatch(username):
        raise ValueError(
            "Use 3-32 characters for your username: letters, numbers, dots, "
            "underscores, or hyphens."
        )
    if len(password) < 8:
        raise ValueError("Your password must be at least 8 characters long.")

    salt = secrets.token_bytes(16)
    password_hash = _password_hash(password, salt)
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        with connection:
            cursor = connection.execute(
                """
                INSERT INTO users (username, password_salt, password_hash)
                VALUES (?, ?, ?)
                ON CONFLICT(username) DO NOTHING
                """,
                (username, salt, password_hash),
            )
            return cursor.rowcount == 1


def authenticate(username: str, password: str) -> str | None:
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        user = connection.execute(
            """
            SELECT username, password_salt, password_hash
            FROM users
            WHERE username = ? COLLATE NOCASE
            """,
            (username.strip(),),
        ).fetchone()

    if user is None:
        return None
    saved_username, salt, saved_hash = user
    if hmac.compare_digest(_password_hash(password, salt), saved_hash):
        return saved_username
    return None


def _load_image(image_bytes: bytes) -> Image.Image:
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            image.load()
            return ImageOps.exif_transpose(image).copy()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValueError("That file could not be opened as an image.") from exc


@st.cache_resource(show_spinner=False)
def get_rembg_session(subject_type: str):
    return new_session(SUBJECT_MODELS[subject_type])


def _remove_background(image: Image.Image, subject_type: str) -> Image.Image:
    normalized_image = BytesIO()
    image.save(normalized_image, format="PNG")
    session = get_rembg_session(subject_type)
    output = remove(
        normalized_image.getvalue(),
        session=session,
        alpha_matting=True,
        alpha_matting_foreground_threshold=240,
        alpha_matting_background_threshold=10,
        alpha_matting_erode_size=5,
        post_process_mask=True,
    )

    if isinstance(output, Image.Image):
        output_image = output.copy()
    elif isinstance(output, (bytes, bytearray)):
        output_image = _load_image(bytes(output))
    else:
        raise RuntimeError("The background remover returned an unsupported result.")

    output_image = output_image.convert("RGBA")
    smoothed_alpha = output_image.getchannel("A").filter(
        ImageFilter.GaussianBlur(radius=0.6)
    )
    output_image.putalpha(smoothed_alpha)
    return output_image


def _resize_for_processing(image: Image.Image) -> Image.Image:
    largest_dimension = max(image.size)
    if largest_dimension <= 800:
        return image

    scale = 800 / largest_dimension
    resized_size = (
        max(1, round(image.width * scale)),
        max(1, round(image.height * scale)),
    )
    return image.resize(resized_size, Image.Resampling.LANCZOS)


def ensure_cutout(
    uploaded_file, file_key: str, subject_type: str
) -> tuple[Image.Image, Image.Image]:
    if (
        st.session_state.get("cutout_file_key") == file_key
        and st.session_state.get("cutout_model") == subject_type
        and st.session_state.get("cutout_image") is not None
        and st.session_state.get("original_resized") is not None
    ):
        return st.session_state["cutout_image"], st.session_state["original_resized"]

    original_image = _load_image(uploaded_file.getvalue())
    original_resized = _resize_for_processing(original_image)
    with st.spinner("Removing background..."):
        cutout_image = _remove_background(original_resized, subject_type)

    st.session_state["cutout_image"] = cutout_image
    st.session_state["original_resized"] = original_resized.copy()
    st.session_state["cutout_file_key"] = file_key
    st.session_state["cutout_model"] = subject_type
    return cutout_image, original_resized


def _render_preview_and_download(
    original_image: Image.Image,
    result_img: Image.Image | None,
    format_key: str,
    download_formats: tuple[str, ...],
) -> None:
    original_column, result_column = st.columns(2, gap="large")
    with original_column:
        st.subheader("Original")
        st.image(original_image, use_container_width=True)
        st.caption(
            f"Dimensions: {original_image.width} x {original_image.height} pixels"
        )

    with result_column:
        st.subheader("Result")
        if result_img is None:
            st.info("Process the image to see your result.")
            return

        st.image(result_img, use_container_width=True)
        st.caption(
            f"Dimensions: {result_img.width} x {result_img.height} pixels"
        )
        download_format = st.selectbox(
            "Download Format",
            download_formats,
            key=format_key,
        )
        download_data, file_name, mime_type = _encode_download_image(
            result_img, download_format
        )
        st.download_button(
            f"Download {download_format}",
            data=download_data,
            file_name=file_name,
            mime=mime_type,
            type="primary",
            use_container_width=True,
            key=f"{format_key}_button",
        )


def _encode_download_image(
    image: Image.Image, download_format: str
) -> tuple[bytes, str, str]:
    if download_format == "JPG":
        white_background = Image.new("RGBA", image.size, "#FFFFFF")
        image_to_save = Image.alpha_composite(
            white_background, image.convert("RGBA")
        ).convert("RGB")
        encoder_format, extension, mime_type = "JPEG", "jpg", "image/jpeg"
    elif download_format == "PNG":
        image_to_save = image.convert("RGBA")
        encoder_format, extension, mime_type = "PNG", "png", "image/png"
    elif download_format == "WEBP":
        image_to_save = image.convert("RGBA")
        encoder_format, extension, mime_type = "WEBP", "webp", "image/webp"
    else:
        raise ValueError(f"Unsupported download format: {download_format}")

    download_buffer = BytesIO()
    image_to_save.save(download_buffer, format=encoder_format)
    return (
        download_buffer.getvalue(),
        f"pixel-alchemy-background.{extension}",
        mime_type,
    )


st.markdown(
    """
    <style>
    .block-container {max-width: 1180px; padding-top: 3rem; padding-bottom: 3rem;}
    [data-testid="stImage"] {
        border: 1px solid rgba(148, 163, 184, 0.22);
        border-radius: 14px;
        overflow: hidden;
    }
    [data-testid="stSidebar"] {border-right: 1px solid rgba(148, 163, 184, 0.16);}
    .brand-mark {color: #a78bfa; font-size: 0.85rem; font-weight: 700;
                 letter-spacing: 0.15em; text-transform: uppercase;}
    .st-key-auth_card {
        max-width: 680px;
        margin: 1rem auto 0;
        padding: 1.75rem 2rem;
        border: 1px solid rgba(148, 163, 184, 0.22);
        border-radius: 18px;
        background: rgba(15, 23, 42, 0.28);
    }
    .auth-brand {
        margin: 0 0 0.5rem;
        color: #a78bfa;
        font-size: 0.85rem;
        font-weight: 700;
        letter-spacing: 0.18em;
        text-align: center;
        text-transform: uppercase;
    }
    .st-key-auth_card [data-testid="stHeading"],
    .st-key-auth_card [data-testid="stCaptionContainer"] {
        text-align: center;
    }
    @media (max-width: 640px) {
        .st-key-auth_card {padding: 1.25rem 1rem;}
    }
    </style>
    """,
    unsafe_allow_html=True,
)

try:
    initialize_database()
except sqlite3.Error as exc:
    st.error(f"Could not initialize the local user database: {exc}")
    st.stop()

st.session_state.setdefault("logged_in", False)
st.session_state.setdefault("username", "")

if not st.session_state["logged_in"]:
    with st.container(key="auth_card"):
        st.markdown(
            '<p class="auth-brand">PIXEL ALCHEMY</p>', unsafe_allow_html=True
        )
        st.title("Pixel Alchemy")
        st.caption("AI Photo Studio")

        login_tab, signup_tab = st.tabs(["Log in", "Create account"])

        with login_tab:
            with st.form("login_form"):
                login_username = st.text_input("Username", key="login_username")
                login_password = st.text_input(
                    "Password", type="password", key="login_password"
                )
                login_submitted = st.form_submit_button(
                    "Log in", type="primary", use_container_width=True
                )

            if login_submitted:
                try:
                    authenticated_username = authenticate(
                        login_username, login_password
                    )
                except sqlite3.Error as exc:
                    st.error(f"Could not access the local user database: {exc}")
                else:
                    if authenticated_username is None:
                        st.error("Those login details don't match an account.")
                    else:
                        st.session_state["logged_in"] = True
                        st.session_state["username"] = authenticated_username
                        st.rerun()

        with signup_tab:
            with st.form("signup_form"):
                signup_username = st.text_input("Username", key="signup_username")
                signup_password = st.text_input(
                    "Password", type="password", key="signup_password"
                )
                confirm_password = st.text_input(
                    "Confirm password", type="password", key="confirm_password"
                )
                create_submitted = st.form_submit_button(
                    "Create account", type="primary", use_container_width=True
                )

            if create_submitted:
                if signup_password != confirm_password:
                    st.error("The passwords do not match.")
                else:
                    try:
                        account_created = create_account(
                            signup_username, signup_password
                        )
                    except ValueError as exc:
                        st.error(str(exc))
                    except sqlite3.Error as exc:
                        st.error(f"Could not save your account locally: {exc}")
                    else:
                        if account_created:
                            st.success(
                                "Account created successfully! Please log in."
                            )
                        else:
                            st.error("That username is already in use.")

    st.stop()

with st.sidebar:
    st.markdown("### Pixel Alchemy")
    st.write(f"Welcome, **{st.session_state['username']}**")
    if st.button("Log out", use_container_width=True):
        st.session_state["logged_in"] = False
        st.session_state["username"] = ""
        st.session_state.pop("cutout_image", None)
        st.session_state.pop("original_resized", None)
        st.session_state.pop("cutout_file_key", None)
        st.session_state.pop("cutout_model", None)
        st.rerun()

    st.divider()
    st.subheader("Your workspace")
    subject_type = st.radio(
        "Subject Type",
        tuple(SUBJECT_MODELS),
        key="subject_type",
    )
    uploaded_file = st.file_uploader(
        "Choose an image",
        type=("png", "jpg", "jpeg", "webp"),
        help="Supported formats: PNG, JPG, JPEG, and WEBP.",
    )
    st.caption(
        "Images are processed locally. The rembg model may download on first use."
    )
    st.divider()
    st.subheader("Upcoming Features (Roadmap)")
    st.caption("AI Image Upscaling (Real-ESRGAN) - Coming in v2")

st.markdown('<p class="brand-mark">PIXEL ALCHEMY STUDIO</p>', unsafe_allow_html=True)
st.title("AI Photo Studio")
st.caption("Remove backgrounds and customize colors locally.")

if uploaded_file is None:
    st.info("Choose an image in the sidebar to get started.")
    st.stop()

image_bytes = uploaded_file.getvalue()
image_key = hashlib.sha256(image_bytes).hexdigest()

try:
    original_image = _load_image(image_bytes)
except ValueError as exc:
    st.error(str(exc))
    st.stop()

cutout_image = st.session_state.get("cutout_image")
original_resized = st.session_state.get("original_resized")
has_current_cutout = (
    st.session_state.get("cutout_file_key") == image_key
    and st.session_state.get("cutout_model") == subject_type
    and cutout_image is not None
    and original_resized is not None
)

remove_tab, color_tab = st.tabs(
    ("Remove Background", "Change Background Color")
)

with remove_tab:
    if st.button("Remove Background", type="primary", key="remove_background"):
        try:
            cutout_image, original_resized = ensure_cutout(
                uploaded_file, image_key, subject_type
            )
            has_current_cutout = True
        except Exception as exc:
            st.error(f"Background removal failed: {exc}")
        else:
            st.rerun()

    _render_preview_and_download(
        original_image,
        cutout_image if has_current_cutout else None,
        "remove_download_format",
        ("PNG", "WEBP"),
    )

with color_tab:
    background_style = st.selectbox(
        "Background Color",
        ("Passport Blue", "White", "Light Gray", "Dark Navy", "Custom Color"),
        key="solid_color_preset",
    )
    color_presets = {
        "Passport Blue": "#2B6CB0",
        "White": "#FFFFFF",
        "Light Gray": "#E2E8F0",
        "Dark Navy": "#1A365D",
        "Custom Color": "#2B6CB0",
    }
    background_color = color_presets[background_style]
    if background_style == "Custom Color":
        background_color = st.color_picker(
            "Pick a custom color", "#2B6CB0", key="custom_background_color"
        )

    if not has_current_cutout and st.button(
        "Prepare Image for Editing",
        type="primary",
        key="process_solid_background",
    ):
        try:
            cutout_image, original_resized = ensure_cutout(
                uploaded_file, image_key, subject_type
            )
            has_current_cutout = True
        except Exception as exc:
            st.error(f"Background removal failed: {exc}")
        else:
            st.rerun()

    solid_result = None
    if has_current_cutout:
        solid_bg = Image.new("RGBA", cutout_image.size, background_color)
        solid_result = Image.alpha_composite(
            solid_bg, cutout_image.convert("RGBA")
        )
    _render_preview_and_download(
        original_image,
        solid_result,
        "solid_download_format",
        ("PNG", "JPG", "WEBP"),
    )
