# app.py
import os
import sqlite3
from datetime import datetime
from io import BytesIO

import streamlit as st
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

# ---------- Config ----------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
DB_PATH = os.path.join(DATA_DIR, "lab_results.db")

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)

# ---------- DB helpers ----------
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lab_no TEXT,
        patient_name TEXT,
        age_gender TEXT,
        refer_doctor TEXT,
        received_on TEXT,
        reported_on TEXT,
        gross_description TEXT,
        microscopic_description TEXT,
        pathologist TEXT,
        diagnosis TEXT,
        created_at TEXT
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS photos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        result_id INTEGER,
        figure_no INTEGER,
        filename TEXT,
        created_at TEXT,
        FOREIGN KEY(result_id) REFERENCES results(id)
    )
    """)
    conn.commit()
    conn.close()

def insert_result(data):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
    INSERT INTO results (lab_no, patient_name, age_gender, refer_doctor, received_on, reported_on,
                         gross_description, microscopic_description, pathologist, diagnosis, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        data.get("lab_no"),
        data.get("patient_name"),
        data.get("age_gender"),
        data.get("refer_doctor"),
        data.get("received_on"),
        data.get("reported_on"),
        data.get("gross_description"),
        data.get("microscopic_description"),
        data.get("pathologist"),
        data.get("diagnosis"),
        datetime.utcnow().isoformat()
    ))
    rid = cur.lastrowid
    conn.commit()
    conn.close()
    return rid

def insert_photo(result_id, figure_no, filename):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
    INSERT INTO photos (result_id, figure_no, filename, created_at)
    VALUES (?, ?, ?, ?)
    """, (result_id, figure_no, filename, datetime.utcnow().isoformat()))
    conn.commit()
    conn.close()

def list_results():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM results ORDER BY created_at DESC")
    rows = cur.fetchall()
    conn.close()
    return rows

def get_result(result_id):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM results WHERE id=?", (result_id,))
    r = cur.fetchone()
    cur.execute("SELECT * FROM photos WHERE result_id=? ORDER BY figure_no", (result_id,))
    photos = cur.fetchall()
    conn.close()
    return r, photos

# ---------- PDF export ----------
def generate_pdf(result_row, photos):
    """
    Return bytes of generated PDF (A4).
    Layout: header (lab info), sections (Gross, Micro), and Figures grid (max 9).
    """
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    margin = 40
    x = margin
    y = h - margin

    # Header
    c.setFont("Helvetica-Bold", 14)
    c.drawString(x, y, "HISTOPATHOLOGY REPORT")
    y -= 20

    # Basic fields in two columns
    c.setFont("Helvetica", 10)
    left_fields = [
        ("Lab No", result_row["lab_no"]),
        ("Patient's Name", result_row["patient_name"]),
        ("Age / Gender", result_row["age_gender"]),
        ("Refer. Dr", result_row["refer_doctor"])
    ]
    right_fields = [
        ("Received on", result_row["received_on"]),
        ("Reported on", result_row["reported_on"]),
        ("Pathologist", result_row["pathologist"])
    ]
    # left
    lx = x
    ly = y
    for label, val in left_fields:
        c.drawString(lx, ly, f"{label}: {val if val else ''}")
        ly -= 14
    # right
    rx = w / 2 + 20
    ry = y
    for label, val in right_fields:
        c.drawString(rx, ry, f"{label}: {val if val else ''}")
        ry -= 14
    y = min(ly, ry) - 12

    # Diagnosis (big)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(x, y, "Pathological Diagnosis")
    y -= 14
    c.setFont("Helvetica", 10)
    diagnosis = result_row["diagnosis"] or ""
    text_obj = c.beginText(x, y)
    text_obj.setLeading(12)
    for line in diagnosis.splitlines():
        text_obj.textLine(line)
    c.drawText(text_obj)
    y = text_obj.getY() - 10

    # Gross description
    c.setFont("Helvetica-Bold", 11)
    c.drawString(x, y, "Gross Description")
    y -= 14
    c.setFont("Helvetica", 10)
    text_obj = c.beginText(x, y)
    text_obj.setLeading(12)
    for line in (result_row["gross_description"] or "").splitlines():
        text_obj.textLine(line)
    c.drawText(text_obj)
    y = text_obj.getY() - 10

    # Microscopic description
    c.setFont("Helvetica-Bold", 11)
    c.drawString(x, y, "Microscopic Description")
    y -= 14
    c.setFont("Helvetica", 10)
    text_obj = c.beginText(x, y)
    text_obj.setLeading(12)
    for line in (result_row["microscopic_description"] or "").splitlines():
        text_obj.textLine(line)
    c.drawText(text_obj)
    y = text_obj.getY() - 20

    # Figures grid (3 columns x 3 rows)
    max_width = (w - 2 * margin - 40) / 3  # space between columns
    img_w = max_width
    img_h = img_w * 0.75
    start_x = x
    start_y = y

    col = 0
    row = 0
    for ph in photos:
        img_path = os.path.join(UPLOAD_DIR, str(result_row["id"]), ph["filename"])
        if not os.path.exists(img_path):
            continue
        # compute position
        px = start_x + col * (img_w + 10)
        py = start_y - row * (img_h + 40)
        if py - img_h < margin:
            # new page
            c.showPage()
            y = h - margin
            start_y = y - 20
            py = start_y
            row = 0
            col = 0
            px = start_x
        # Draw image
        try:
            pil = Image.open(img_path)
            # Resize keeping aspect for fitting box
            pil.thumbnail((img_w, img_h))
            ir = ImageReader(pil)
            c.drawImage(ir, px, py - pil.height, width=pil.width, height=pil.height)
            # caption
            c.setFont("Helvetica", 9)
            c.drawString(px, py - pil.height - 12, f"Figure - ({ph['figure_no']})")
        except Exception as e:
            print("Error embedding image:", e)
        col += 1
        if col >= 3:
            col = 0
            row += 1

    c.save()
    pdf_bytes = buf.getvalue()
    buf.close()
    return pdf_bytes

# ---------- Streamlit UI ----------
st.set_page_config(page_title="Lab Result Entry", layout="wide")
st.title("Laboratory Result Entry & Photo Attachment System")

init_db()

menu = st.sidebar.selectbox("Menu", ["New Result", "Results List"])

if menu == "New Result":
    st.header("Enter New Result")
    with st.form("result_form", clear_on_submit=False):
        col1, col2 = st.columns(2)
        with col1:
            lab_no = st.text_input("Lab No")
            patient_name = st.text_input("Patient's Name")
            age = st.text_input("Age")
            gender = st.selectbox("Gender", ["", "M", "F", "Other"])
            age_gender = f"{age} / {gender}" if age or gender else ""
            refer_dr = st.text_input("Refer. Dr")
        with col2:
            received_on = st.date_input("Received on", value=datetime.today())
            reported_on = st.date_input("Reported on", value=datetime.today())
            pathologist = st.text_input("Reported Pathologist")
            diagnosis = st.text_area("Diagnosis", height=80)
        gross_desc = st.text_area("Gross Description", height=100)
        micro_desc = st.text_area("Microscopic Description", height=120)

        st.markdown("**Upload Figures (optional)** — you can upload up to 9 images. Set the figure number for each.")
        # dynamic file uploader list
        uploaded_photos = []
        cols = st.columns(3)
        for i in range(1, 10):
            c = cols[(i-1) % 3]
            with c:
                file = st.file_uploader(f"Figure {i}", type=["png", "jpg", "jpeg"], key=f"fig_{i}")
                if file is not None:
                    uploaded_photos.append((i, file))

        submitted = st.form_submit_button("Save Result")
        if submitted:
            data = {
                "lab_no": lab_no,
                "patient_name": patient_name,
                "age_gender": age_gender,
                "refer_doctor": refer_dr,
                "received_on": received_on.strftime("%Y-%m-%d"),
                "reported_on": reported_on.strftime("%Y-%m-%d"),
                "gross_description": gross_desc,
                "microscopic_description": micro_desc,
                "pathologist": pathologist,
                "diagnosis": diagnosis
            }
            rid = insert_result(data)
            # save uploaded photos
            result_folder = os.path.join(UPLOAD_DIR, str(rid))
            os.makedirs(result_folder, exist_ok=True)
            for fig_no, file in uploaded_photos:
                # create safe filename
                ext = file.name.split(".")[-1]
                fname = f"figure_{fig_no}.{ext}"
                fpath = os.path.join(result_folder, fname)
                # write bytes
                with open(fpath, "wb") as f:
                    f.write(file.getbuffer())
                insert_photo(rid, fig_no, fname)
            st.success(f"Saved result (id={rid}). You can view it in 'Results List'.")

elif menu == "Results List":
    st.header("Saved Results")
    rows = list_results()
    for r in rows:
        with st.expander(f"{r['lab_no']} — {r['patient_name']} [{r['reported_on']}] (id={r['id']})"):
            st.write("Diagnosis:", r["diagnosis"])
            cols = st.columns([1, 1, 1, 1])
            if st.button("View / Export PDF", key=f"view_{r['id']}"):
                result_row, photos = get_result(r["id"])
                # show basic preview
                st.subheader("Preview")
                st.write("Lab No:", result_row["lab_no"])
                st.write("Patient:", result_row["patient_name"])
                st.write("Diagnosis:", result_row["diagnosis"])
                # display photos
                for ph in photos:
                    img_path = os.path.join(UPLOAD_DIR, str(result_row["id"]), ph["filename"])
                    if os.path.exists(img_path):
                        st.image(img_path, caption=f"Figure {ph['figure_no']}", use_column_width=True)
                # generate PDF
                pdf_bytes = generate_pdf(result_row, photos)
                st.download_button("Download PDF", data=pdf_bytes, file_name=f"result_{result_row['id']}.pdf", mime="application/pdf")
