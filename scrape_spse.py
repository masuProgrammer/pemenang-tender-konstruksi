import requests
import json
import re
import time
from datetime import datetime
from bs4 import BeautifulSoup

BASE_URL = "https://spse.inaproc.id/kalbarprov"
CURRENT_YEAR = datetime.now().year

HEADERS = {
    "accept": "application/json, text/javascript, */*; q=0.01",
    "accept-language": "en-US,en;q=0.9,id;q=0.8,ms;q=0.7",
    "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
    "origin": "https://spse.inaproc.id",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36",
    "x-requested-with": "XMLHttpRequest",
    "sec-ch-ua": '"Not:A-Brand";v="99", "Google Chrome";v="145", "Chromium";v="145"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}

STATUS_COL = 3

# Column mapping for Tender (dt/lelang)
TENDER_KEYS = [
    "kode",               # 0
    "nama_paket",         # 1
    "instansi",           # 2
    "tahapan",            # 3
    "hps",                # 4
    "metode_kualifikasi", # 5
    "jenis_pengadaan",    # 6
    "metode_evaluasi",    # 7
    "kategori",           # 8
    "jumlah_peserta",     # 9
    "nilai_kontrak",      # 10
    "col_11",             # 11
    "col_12",             # 12
    "col_13",             # 13
    "col_14",             # 14
    "col_15",             # 15
]

# Column mapping for Non-Tender (dt/pl)
NONTENDER_KEYS = [
    "kode",               # 0
    "nama_paket",         # 1
    "instansi",           # 2
    "tahapan",            # 3
    "hps",                # 4
    "metode_pengadaan",   # 5
    "kategori",           # 6
    "col_7",              # 7
    "nilai_kontrak",      # 8
    "jumlah_peserta",     # 9
    "col_10",             # 10
    "col_11",             # 11
]


def row_to_dict(row, keys):
    """Convert array row to dict with readable keys."""
    result = {}
    for i, val in enumerate(row):
        key = keys[i] if i < len(keys) else f"col_{i}"
        if val is not None:
            result[key] = val
    return result


def clean_text(text):
    """Clean whitespace from extracted text."""
    if not text:
        return ""
    return re.sub(r'\s+', ' ', text.strip())


def fetch_pemenang(session, kode, is_nontender=False):
    """Fetch winner data from pemenang page. Uses different URL for tender vs non-tender."""
    if is_nontender:
        url = f"{BASE_URL}/evaluasinontender/{kode}/pemenang"
    else:
        url = f"{BASE_URL}/evaluasi/{kode}/pemenang"
    try:
        resp = session.get(url, headers={
            "user-agent": HEADERS["user-agent"],
            "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        })
        resp.raise_for_status()
    except requests.RequestException as e:
        return {"error": str(e)}

    soup = BeautifulSoup(resp.text, "html.parser")

    info = {}
    outer_table = soup.select_one("div.content > table.table")
    if not outer_table:
        return {"error": "Tabel pemenang tidak ditemukan"}

    for tr in outer_table.find_all("tr", recursive=False):
        th = tr.find("th", class_="bgwarning")
        td = tr.find("td")
        if th and td:
            key = clean_text(th.get_text())
            val = clean_text(td.get_text())
            if key == "Satuan Kerja":
                info["satuan_kerja"] = val
            elif key == "Pagu":
                info["pagu"] = val
            elif key == "HPS":
                info["hps_detail"] = val

    pemenang_list = []
    inner_table = outer_table.select_one("table.table")
    if inner_table:
        rows = inner_table.find_all("tr")
        for tr in rows[1:]:
            cols = tr.find_all("td")
            if len(cols) >= 6:
                pemenang_list.append({
                    "nama": clean_text(cols[0].get_text()),
                    "alamat": clean_text(cols[1].get_text()),
                    "npwp": clean_text(cols[2].get_text()),
                    "harga_penawaran": clean_text(cols[3].get_text()),
                    "harga_terkoreksi": clean_text(cols[4].get_text()),
                    "harga_negosiasi": clean_text(cols[5].get_text()),
                })

    return {
        **info,
        "pemenang": pemenang_list,
    }


def get_session(page_url, referer):
    """Visit a page to get a fresh session cookie and authenticity token."""
    session = requests.Session()
    resp = session.get(
        page_url,
        headers={
            "user-agent": HEADERS["user-agent"],
            "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    )
    resp.raise_for_status()

    cookie_val = session.cookies.get("SPSE_SESSION", "")
    at_match = re.search(r"___AT=([a-f0-9]+)", cookie_val)
    token = at_match.group(1) if at_match else ""

    if not token:
        raise RuntimeError("Gagal mendapatkan authenticity token dari session cookie")

    session.headers.update(HEADERS)
    session.headers["referer"] = referer

    return session, token


def build_form_data(draw=1, start=0, length=100, token=""):
    """Build DataTables server-side POST data."""
    data = {
        "draw": str(draw),
        "start": str(start),
        "length": str(length),
        "search[value]": "",
        "search[regex]": "false",
        "order[0][column]": "5",
        "order[0][dir]": "desc",
        "authenticityToken": token,
    }
    for i in range(6):
        prefix = f"columns[{i}]"
        data[f"{prefix}[data]"] = str(i)
        data[f"{prefix}[name]"] = ""
        data[f"{prefix}[searchable]"] = "false" if i == 3 else "true"
        data[f"{prefix}[orderable]"] = "false" if i == 3 else "true"
        data[f"{prefix}[search][value]"] = ""
        data[f"{prefix}[search][regex]"] = "false"
    return data


def fetch_paginated(session, token, api_url, api_params, column_keys, status_filter, page_size=100):
    """Generic paginated fetch, filter by status, convert to dict."""
    all_data = []
    filtered_data = []
    start = 0
    draw = 1

    while True:
        form_data = build_form_data(
            draw=draw, start=start, length=page_size, token=token
        )

        resp = session.post(api_url, params=api_params, data=form_data)
        resp.raise_for_status()
        result = resp.json()

        rows = result.get("data", [])
        if not rows:
            break

        all_data.extend(rows)

        selesai = [
            row_to_dict(r, column_keys) for r in rows
            if status_filter in str(r[STATUS_COL])
        ]
        filtered_data.extend(selesai)

        print(
            f"  Page {draw}: {len(rows)} rows "
            f"({len(selesai)} selesai) | "
            f"Total: {len(all_data)} fetched, {len(filtered_data)} selesai"
        )

        start += page_size
        draw += 1

        if len(rows) < page_size:
            break

        time.sleep(0.5)

    print(
        f"  Done: {len(all_data)} total rows, "
        f"{len(filtered_data)} '{status_filter}'"
    )
    return filtered_data


def fetch_detail_pemenang(session, data_list, is_nontender=False, label=""):
    """Fetch pemenang detail for each item in data_list."""
    total = len(data_list)
    print(f"\n  Fetching data pemenang untuk {total} paket {label}...")
    for i, paket in enumerate(data_list):
        kode = paket["kode"]
        nama = paket.get("nama_paket", "")[:50]
        print(f"    [{i+1}/{total}] {kode} - {nama}...")
        paket["detail_pemenang"] = fetch_pemenang(session, kode, is_nontender=is_nontender)
        time.sleep(0.3)


def save_json(data, output_file, tahun, jenis, status_filter):
    """Save data to JSON file."""
    output = {
        "tahun": tahun,
        "jenis": jenis,
        "filter": status_filter,
        "count": len(data),
        "data": data,
    }
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"  >> {len(data)} paket saved to {output_file}")


# ── Tender ──────────────────────────────────────────────────

def fetch_tender(tahun, kategori_id=2):
    """Fetch tender data filtered 'Tender Sudah Selesai' + pemenang."""
    page_url = (
        f"{BASE_URL}/lelang"
        f"?kategoriId={kategori_id}&tahun={tahun}&instansiId=&rekanan="
        f"&kontrak_status=&kontrak_tipe="
    )
    session, token = get_session(page_url, page_url)
    print(f"  Session acquired, token: {token[:16]}...")

    data = fetch_paginated(
        session, token,
        api_url=f"{BASE_URL}/dt/lelang",
        api_params={
            "kategoriId": kategori_id,
            "rekanan": "",
            "tahun": tahun,
            "instansiId": "",
        },
        column_keys=TENDER_KEYS,
        status_filter="Tender Sudah Selesai",
    )

    fetch_detail_pemenang(session, data, is_nontender=False, label="(tender)")
    return data


# ── Non-Tender ──────────────────────────────────────────────

def fetch_nontender(tahun, kategori_id=2):
    """Fetch non-tender data filtered 'Paket Sudah Selesai' + pemenang."""
    page_url = (
        f"{BASE_URL}/nontender"
        f"?kategoriId={kategori_id}&tahun={tahun}&instansiId=&rekanan="
    )
    session, token = get_session(page_url, page_url)
    print(f"  Session acquired, token: {token[:16]}...")

    data = fetch_paginated(
        session, token,
        api_url=f"{BASE_URL}/dt/pl",
        api_params={
            "kategoriId": kategori_id,
            "rekanan": "",
            "tahun": tahun,
            "instansiId": "",
        },
        column_keys=NONTENDER_KEYS,
        status_filter="Paket Sudah Selesai",
    )

    fetch_detail_pemenang(session, data, is_nontender=True, label="(non-tender)")
    return data


# ── Main ────────────────────────────────────────────────────

def main():
    tahun_list = sorted(set([2025, CURRENT_YEAR]))

    grand_total = 0

    for tahun in tahun_list:
        # ── Tender ──
        print(f"\n{'='*60}")
        print(f"TENDER | Tahun {tahun} | kategoriId=2 (Konstruksi)")
        print(f"{'='*60}")

        tender_data = fetch_tender(tahun=tahun, kategori_id=2)
        save_json(tender_data, f"tender_selesai_kalbarprov_{tahun}.json",
                  tahun, "tender", "Tender Sudah Selesai")
        grand_total += len(tender_data)

        # ── Non-Tender ──
        print(f"\n{'='*60}")
        print(f"NON-TENDER | Tahun {tahun}")
        print(f"{'='*60}")

        nontender_data = fetch_nontender(tahun=tahun)
        save_json(nontender_data, f"nontender_selesai_kalbarprov_{tahun}.json",
                  tahun, "non-tender", "Paket Sudah Selesai")
        grand_total += len(nontender_data)

    print(f"\n{'='*60}")
    print(f"GRAND TOTAL: {grand_total} paket selesai")
    print(f"Files:")
    for tahun in tahun_list:
        print(f"  - tender_selesai_kalbarprov_{tahun}.json")
        print(f"  - nontender_selesai_kalbarprov_{tahun}.json")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
