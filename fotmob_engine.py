from datetime import datetime, timedelta
import json
import os
import re
import subprocess
import sys
from playwright.sync_api import sync_playwright

SAHA_MAC_SAYISI = 10
_chromium_hazir = False


def _chromium_kurulum_kontrol():
  global _chromium_hazir
  if _chromium_hazir:
    return
  subprocess.run(
      [sys.executable, "-m", "playwright", "install", "chromium"],
      check=False,
  )
  _chromium_hazir = True


def today_yyyymmdd():
  return datetime.now().strftime("%Y%m%d")


def to_float(val):
  if val is None:
    return None
  if isinstance(val, (int, float)):
    return float(val)
  s = str(val).strip().split()[0].replace("%", "").replace(",", ".")
  try:
    return float(s)
  except Exception:
    return None


def parse_all_stats(stats_obj):
  out = {}
  if not isinstance(stats_obj, dict):
    return out
  periods = stats_obj.get("Periods") or {}
  all_p = periods.get("All") or {}
  for grp in all_p.get("stats") or []:
    for item in grp.get("stats") or []:
      key = item.get("key")
      vals = item.get("stats")
      if key and isinstance(vals, list) and len(vals) == 2:
        out[key] = vals
  return out


def mac_zamani_formatla(mac):
  status_obj = mac.get("status") or {}
  utc_str = status_obj.get("utcTime", "")[:16]
  if not utc_str:
    return "Tarih Belirsiz"
  try:
    tr_dt = datetime.strptime(utc_str, "%Y-%m-%dT%H:%M") + timedelta(hours=3)
    return tr_dt.strftime("%d.%m.%Y - %H:%M")
  except Exception:
    return utc_str


def _norm_tr(s):
  s = (s or "").strip()
  low_tr = s.replace("İ", "i").replace("I", "ı").lower()
  low_en = s.replace("İ", "I").replace("ı", "i").lower()
  return low_tr, low_en


def _extract_fixtures_list(team_payload):
  if not isinstance(team_payload, dict):
    return []
  fx = team_payload.get("fixtures")
  if isinstance(fx, dict):
    all_fx = fx.get("allFixtures")
    if isinstance(all_fx, dict) and isinstance(all_fx.get("fixtures"), list):
      return all_fx.get("fixtures")
    if isinstance(fx.get("fixtures"), list):
      return fx.get("fixtures")
  return []


def _browser_baslat(p):
  return p.chromium.launch(
      headless=True,
      args=[
          "--no-sandbox",
          "--disable-dev-shm-usage",
          "--disable-blink-features=AutomationControlled",
      ],
  )


def takim_aday_maclarini_getir(takim_adi_sorgu, limit=5):
  low_tr, low_en = _norm_tr(takim_adi_sorgu)
  if len(low_tr) < 2:
    return "warning", "⚠️ Lütfen en az 2 harfli bir takım adı girin.", []

  secilen_id = None
  secilen_isim = None
  team_payload = None
  matches_payload = None

  def _eslesiyor_mu(aday_ad, aday_slug=""):
    t_tr, t_en = _norm_tr(aday_ad)
    s_tr, s_en = _norm_tr(aday_slug)
    return (
        low_tr in t_tr
        or low_en in t_en
        or low_tr in s_tr
        or low_en in s_en
    )

  def _find_team_in_obj(obj):
    if isinstance(obj, dict):
      t_id = obj.get("id")
      t_name = obj.get("name") or obj.get("title") or ""
      t_slug = obj.get("slug") or obj.get("url") or ""
      if t_id and isinstance(t_name, str) and t_name.strip():
        if _eslesiyor_mu(t_name, str(t_slug)):
          if any(
              k in obj
              for k in ("fixtures", "teamId", "ccode", "country", "slug", "url")
          ) or str(obj.get("type", "")).lower() in ("team", "club"):
            return str(t_id), t_name.strip()
      for v in obj.values():
        res = _find_team_in_obj(v)
        if res:
          return res
    elif isinstance(obj, list):
      for item in obj:
        res = _find_team_in_obj(item)
        if res:
          return res
    return None

  _chromium_kurulum_kontrol()

  with sync_playwright() as p:
    browser = _browser_baslat(p)
    context = browser.new_context(
        locale="tr-TR",
        timezone_id="Europe/Istanbul",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            " (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
    )
    context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
    )
    page = context.new_page()

    def on_response(resp):
      nonlocal team_payload, matches_payload, secilen_id, secilen_isim
      if resp.status != 200:
        return
      url = resp.url
      if "/api/data/matches" in url and matches_payload is None:
        try:
          matches_payload = resp.json()
        except Exception:
          pass
      elif "/api/data/teams" in url:
        if not secilen_id or f"id={secilen_id}" in url:
          try:
            team_payload = resp.json()
          except Exception:
            pass
      elif "search" in url or "suggest" in url:
        if not secilen_id:
          try:
            data = resp.json()
            found = _find_team_in_obj(data)
            if found:
              secilen_id, secilen_isim = found
          except Exception:
            pass

    page.on("response", on_response)

    try:
      page.goto(
          "https://www.fotmob.com/tr",
          wait_until="domcontentloaded",
          timeout=30000,
      )
      page.wait_for_timeout(4000)
    except Exception:
      pass

    if isinstance(matches_payload, dict):
      for lg in matches_payload.get("leagues") or []:
        for m in lg.get("matches") or []:
          for side in ("home", "away"):
            side_obj = m.get(side) or {}
            t_name = side_obj.get("name") or ""
            t_id = side_obj.get("id")
            if t_id and _eslesiyor_mu(t_name):
              secilen_id = str(t_id)
              secilen_isim = t_name
              break
          if secilen_id:
            break
        if secilen_id:
          break

    if not secilen_id:
      try:
        search_input = page.locator(
            "input[type='search'], input[placeholder*='Ara'],"
            " input[placeholder*='Search'], input[aria-label*='Search'],"
            " input[aria-label*='Ara']"
        ).first
        if search_input.count() > 0:
          search_input.click()
          search_input.fill(takim_adi_sorgu.strip())
          search_input.press("Enter")
          page.wait_for_timeout(4500)

          aday_linkler = page.evaluate(
              """() => {
                const anchors = Array.from(document.querySelectorAll('a[href*="/teams/"]'));
                return anchors.map(a => ({
                  href: a.getAttribute('href') || '',
                  text: (a.innerText || a.textContent || '').trim()
                }));
              }"""
          )
          for item in aday_linkler or []:
            href = item.get("href") or ""
            text = (item.get("text") or "").strip()
            m = re.search(r"/teams/(\d+)", href)
            if not m:
              continue
            tid = m.group(1)
            slug = href.split("/")[-1].replace("-", " ")
            if _eslesiyor_mu(text, slug):
              secilen_id = tid
              secilen_isim = text or slug.title()
              break
      except Exception:
        pass

    if not secilen_id:
      for sorgu_metni in dict.fromkeys([takim_adi_sorgu.strip(), low_en, low_tr]):
        if not sorgu_metni:
          continue
        try:
          raw_s = page.evaluate(
              """async (q) => {
                const r = await fetch(`/api/search/suggest?term=${encodeURIComponent(q)}`);
                if (!r.ok) return null;
                return await r.json();
              }""",
              sorgu_metni,
          )
          if isinstance(raw_s, (dict, list)):
            found = _find_team_in_obj(raw_s)
            if found:
              secilen_id, secilen_isim = found
              break
        except Exception:
          pass

        try:
          page.goto(
              f"https://www.fotmob.com/tr/search?q={sorgu_metni}",
              wait_until="domcontentloaded",
              timeout=30000,
          )
          page.wait_for_timeout(5000)

          aday_linkler = page.evaluate(
              """() => {
                const anchors = Array.from(document.querySelectorAll('a[href*="/teams/"]'));
                return anchors.map(a => ({
                  href: a.getAttribute('href') || '',
                  text: (a.innerText || a.textContent || '').trim()
                }));
              }"""
          )
          for item in aday_linkler or []:
            href = item.get("href") or ""
            text = (item.get("text") or "").strip()
            m = re.search(r"/teams/(\d+)", href)
            if not m:
              continue
            tid = m.group(1)
            slug = href.split("/")[-1].replace("-", " ")
            if _eslesiyor_mu(text, slug):
              secilen_id = tid
              secilen_isim = text or slug.title()
              break

          if not secilen_id:
            nd_raw = page.evaluate(
                "() => document.getElementById('__NEXT_DATA__')?.textContent"
                " || ''"
            )
            if nd_raw:
              try:
                found = _find_team_in_obj(json.loads(nd_raw))
                if found:
                  secilen_id, secilen_isim = found
              except Exception:
                pass

          if not secilen_id:
            html_src = page.content() or ""
            for m_link in re.finditer(
                r'["\']?(/teams/(\d+)/[^"\'\s<>]+)["\']?', html_src
            ):
              full_path, tid = m_link.group(1), m_link.group(2)
              slug = full_path.split("/")[-1].replace("-", " ")
              if _eslesiyor_mu(slug, slug):
                secilen_id = tid
                secilen_isim = slug.title()
                break
        except Exception:
          pass

        if secilen_id:
          break

    if not secilen_id:
      browser.close()
      return (
          "error",
          f"❌ '{takim_adi_sorgu}' adına uygun bir takım bulunamadı.",
          [],
      )

    page.goto(
        f"https://www.fotmob.com/tr/teams/{secilen_id}/overview",
        wait_until="domcontentloaded",
        timeout=30000,
    )
    page.wait_for_timeout(4000)

    if not isinstance(team_payload, dict):
      try:
        raw_t = page.evaluate(
            """async (tid) => {
              const r = await fetch(`/api/data/teams?id=${encodeURIComponent(tid)}`);
              if (!r.ok) return null;
              return await r.json();
            }""",
            secilen_id,
        )
        if isinstance(raw_t, dict):
          team_payload = raw_t
      except Exception:
        pass

    if not isinstance(team_payload, dict):
      try:
        nd_raw = page.evaluate(
            "() => document.getElementById('__NEXT_DATA__')?.textContent || ''"
        )
        if nd_raw:
          nd = json.loads(nd_raw)
          pp = (nd.get("props") or {}).get("pageProps") or {}
          if isinstance(pp, dict):
            team_payload = pp
      except Exception:
        pass

    browser.close()

  tum_maclar = _extract_fixtures_list(team_payload)
  gelecek_maclar = [
      m
      for m in tum_maclar
      if isinstance(m, dict)
      and not (m.get("status") or {}).get("finished")
      and not (m.get("status") or {}).get("cancelled")
  ]

  if not gelecek_maclar:
    return (
        "info",
        f"ℹ️ **{secilen_isim or takim_adi_sorgu}** takımının yaklaşan planlı bir maçı bulunamadı.",
        [],
    )

  aday_listesi = []
  for m in gelecek_maclar[:limit]:
    ev_obj = m.get("home") or {}
    dep_obj = m.get("away") or {}
    turnuva_obj = m.get("tournament") or {}
    lig_adi = (
        turnuva_obj.get("name") or m.get("leagueName") or "Bilinmeyen Lig"
    )
    aday_listesi.append({
        "id": str(m.get("id") or ""),
        "ev_id": str(ev_obj.get("id") or ""),
        "ev_adi": ev_obj.get("name") or "",
        "dep_id": str(dep_obj.get("id") or ""),
        "dep_adi": dep_obj.get("name") or "",
        "lig_adi": lig_adi,
        "mac_zamani": mac_zamani_formatla(m),
    })

  return "ok", None, aday_listesi


def _takim_fikstur_ve_detay_cek(
    page, team_id, ev_mi_durumu, saha_adet=SAHA_MAC_SAYISI, match_details=None
):
  if match_details is None:
    match_details = {}

  team_payload = None

  def on_team_resp(resp):
    nonlocal team_payload
    if (
        resp.status == 200
        and "/api/data/teams" in resp.url
        and f"id={team_id}" in resp.url
    ):
      try:
        team_payload = resp.json()
      except Exception:
        pass

  page.on("response", on_team_resp)
  page.goto(
      f"https://www.fotmob.com/tr/teams/{team_id}/overview",
      wait_until="domcontentloaded",
      timeout=30000,
  )
  page.wait_for_timeout(4000)
  page.remove_listener("response", on_team_resp)

  if not isinstance(team_payload, dict):
    try:
      raw_t = page.evaluate(
          """async (tid) => {
            const r = await fetch(`/api/data/teams?id=${encodeURIComponent(tid)}`);
            if (!r.ok) return null;
            return await r.json();
          }""",
          str(team_id),
      )
      if isinstance(raw_t, dict):
        team_payload = raw_t
    except Exception:
      pass

  if not isinstance(team_payload, dict):
    try:
      nd_raw = page.evaluate(
          "() => document.getElementById('__NEXT_DATA__')?.textContent || ''"
      )
      if nd_raw:
        nd = json.loads(nd_raw)
        pp = (nd.get("props") or {}).get("pageProps") or {}
        if isinstance(pp, dict):
          team_payload = pp
    except Exception:
      pass

  tum_maclar = _extract_fixtures_list(team_payload)
  bitenler = [
      m for m in tum_maclar if (m.get("status") or {}).get("finished")
  ]

  if ev_mi_durumu:
    saha_maclari = [
        m
        for m in bitenler
        if str((m.get("home") or {}).get("id")) == str(team_id)
    ][-saha_adet:]
  else:
    saha_maclari = [
        m
        for m in bitenler
        if str((m.get("away") or {}).get("id")) == str(team_id)
    ][-saha_adet:]

  for m in saha_maclari:
    mid = str(m.get("id") or "")
    if mid and mid not in match_details:
      page.goto(
          f"https://www.fotmob.com/tr/match/{mid}",
          wait_until="domcontentloaded",
          timeout=25000,
      )
      page.wait_for_timeout(1500)

  return saha_maclari


def _saha_ozeti_hesapla_colab(mac_listesi, takim_id, match_details):
  if not mac_listesi:
    return None

  atilan_gol, yenilen_gol = 0.0, 0.0
  for m in mac_listesi:
    ev_mi = str((m.get("home") or {}).get("id")) == str(takim_id)
    ev_skor = to_float((m.get("home") or {}).get("score")) or 0.0
    dep_skor = to_float((m.get("away") or {}).get("score")) or 0.0
    if ev_mi:
      atilan_gol += ev_skor
      yenilen_gol += dep_skor
    else:
      atilan_gol += dep_skor
      yenilen_gol += ev_skor

  mac_adet = len(mac_listesi)
  atilan_ort = round(atilan_gol / mac_adet, 2)
  yenilen_ort = round(yenilen_gol / mac_adet, 2)

  toplam_sut, isabetli_sut, toplam_xg, toplam_xga, toplam_rakip_sut = (
      0.0,
      0.0,
      0.0,
      0.0,
      0.0,
  )
  istatistikli_mac, xg_mac_sayaci = 0, 0

  for m in mac_listesi:
    mid = str(m.get("id") or "")
    ev_mi = str((m.get("home") or {}).get("id")) == str(takim_id)
    indeks = 0 if ev_mi else 1
    rakip_indeks = 1 if ev_mi else 0

    veri = match_details.get(mid) or {}
    st = parse_all_stats((veri.get("content") or {}).get("stats"))

    t_sut = (
        to_float(st["total_shots"][indeks]) if "total_shots" in st else 0.0
    )
    r_sut = (
        to_float(st["total_shots"][rakip_indeks])
        if "total_shots" in st
        else 0.0
    )
    i_sut = (
        to_float(st["ShotsOnTarget"][indeks]) if "ShotsOnTarget" in st else 0.0
    )
    xg = (
        to_float(st["expected_goals"][indeks])
        if "expected_goals" in st
        else 0.0
    )
    xga = (
        to_float(st["expected_goals"][rakip_indeks])
        if "expected_goals" in st
        else 0.0
    )

    if t_sut and t_sut > 0:
      toplam_sut += t_sut
      isabetli_sut += i_sut or 0.0
      toplam_rakip_sut += r_sut or 0.0
      istatistikli_mac += 1
    if (xg and xg > 0) or (xga and xga > 0):
      toplam_xg += xg or 0.0
      toplam_xga += xga or 0.0
      xg_mac_sayaci += 1

  mac_basi_sut = (
      round(toplam_sut / istatistikli_mac, 1) if istatistikli_mac > 0 else 0.0
  )
  rakip_mac_basi_sut = (
      round(toplam_rakip_sut / istatistikli_mac, 1)
      if istatistikli_mac > 0
      else 0.0
  )
  isabet_yuzdesi = (
      round((isabetli_sut / toplam_sut) * 100, 1) if toplam_sut > 0 else 0.0
  )

  if xg_mac_sayaci > 0:
    xg_ort = round(toplam_xg / xg_mac_sayaci, 2)
    xga_ort = round(toplam_xga / xg_mac_sayaci, 2)
  else:
    xg_ort = round((atilan_ort * 0.65) + (mac_basi_sut * 0.06), 2)
    xga_ort = round((yenilen_ort * 0.65) + (rakip_mac_basi_sut * 0.06), 2)

  return {
      "mac_adet": mac_adet,
      "atilan_ort": atilan_ort,
      "yenilen_ort": yenilen_ort,
      "mac_basi_sut": mac_basi_sut,
      "isabet_yuzdesi": isabet_yuzdesi,
      "xg_ort": xg_ort,
      "xga_ort": xga_ort,
  }


def onaylanan_maci_analiz_et(mac_bilgi, max_saha_mac=SAHA_MAC_SAYISI):
  ev_id = str(mac_bilgi["ev_id"])
  ev_adi = mac_bilgi["ev_adi"]
  dep_id = str(mac_bilgi["dep_id"])
  dep_adi = mac_bilgi["dep_adi"]
  lig_adi = mac_bilgi["lig_adi"]
  mac_zamani = mac_bilgi["mac_zamani"]

  match_details = {}

  _chromium_kurulum_kontrol()

  with sync_playwright() as p:
    browser = _browser_baslat(p)
    context = browser.new_context(
        locale="tr-TR", timezone_id="Europe/Istanbul"
    )
    page = context.new_page()

    def on_detail_resp(resp):
      if resp.status == 200 and "matchDetails" in resp.url:
        m = re.search(r"matchId=(\d+)", resp.url)
        if m:
          try:
            match_details[m.group(1)] = resp.json()
          except Exception:
            pass

    page.on("response", on_detail_resp)

    ev_maclari = _takim_fikstur_ve_detay_cek(
        page,
        ev_id,
        ev_mi_durumu=True,
        saha_adet=max_saha_mac,
        match_details=match_details,
    )
    dep_maclari = _takim_fikstur_ve_detay_cek(
        page,
        dep_id,
        ev_mi_durumu=False,
        saha_adet=max_saha_mac,
        match_details=match_details,
    )

    browser.close()

  ev_saha = _saha_ozeti_hesapla_colab(ev_maclari, ev_id, match_details)
  dep_saha = _saha_ozeti_hesapla_colab(dep_maclari, dep_id, match_details)

  if not ev_saha or not dep_saha:
    return (
        "warning",
        "⚠️ Takımların iç/dış saha geçmiş maç istatistikleri yetersiz.",
    )

  k3 = round((ev_saha.get("xg_ort", 0) + dep_saha.get("xga_ort", 0)) / 2.0, 2)
  k7 = round(
      (ev_saha.get("atilan_ort", 0) + dep_saha.get("yenilen_ort", 0)) / 2.0, 2
  )
  k4 = round((dep_saha.get("xg_ort", 0) + ev_saha.get("xga_ort", 0)) / 2.0, 2)
  k8 = round(
      (dep_saha.get("atilan_ort", 0) + ev_saha.get("yenilen_ort", 0)) / 2.0, 2
  )

  k3_k4_toplam = round(k3 + k4, 2)
  k7_k8_toplam = round(k7 + k8, 2)

  def stat_karti(baslik, etiket, t_saha):
    t_saha_atilan = t_saha.get("atilan_ort", 0)
    t_saha_yenilen = t_saha.get("yenilen_ort", 0)
    t_saha_sut = t_saha.get("mac_basi_sut", 0)
    t_saha_isabet = t_saha.get("isabet_yuzdesi", 0)
    t_saha_xg = t_saha.get("xg_ort", 0)
    t_saha_xga = t_saha.get("xga_ort", 0)

    return f"""
    <div style="background:#f0fdf4; border:1px solid #86efac; border-radius:12px; padding:12px; margin-bottom:10px; color:#0f172a;">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
        <span style="font-weight:700; font-size:15px;">{baslik}</span>
        <span style="background:#dcfce7; color:#166534; font-size:11px; font-weight:600; padding:3px 8px; border-radius:999px;">{etiket} (Son {t_saha.get('mac_adet', 0)} Maç)</span>
      </div>
      <div style="display:grid; grid-template-columns:repeat(2, 1fr); gap:6px; text-align:center;">
        <div style="background:#ffffff; padding:8px; border-radius:8px; border:1px solid #e2e8f0;">
          <div style="font-size:11px; color:#64748b;">Atılan Gol Ort.</div>
          <div style="font-size:15px; font-weight:700;">{t_saha_atilan}</div>
        </div>
        <div style="background:#ffffff; padding:8px; border-radius:8px; border:1px solid #e2e8f0;">
          <div style="font-size:11px; color:#64748b;">Yenilen Gol Ort.</div>
          <div style="font-size:15px; font-weight:700;">{t_saha_yenilen}</div>
        </div>
        <div style="background:#ffffff; padding:8px; border-radius:8px; border:1px solid #e2e8f0;">
          <div style="font-size:11px; color:#64748b;">Maç Başı Şut</div>
          <div style="font-size:15px; font-weight:700;">{t_saha_sut}</div>
        </div>
        <div style="background:#ffffff; padding:8px; border-radius:8px; border:1px solid #e2e8f0;">
          <div style="font-size:11px; color:#64748b;">Şut İsabet %</div>
          <div style="font-size:15px; font-weight:700; color:#15803d;">%{t_saha_isabet}</div>
        </div>
        <div style="background:#ffffff; padding:8px; border-radius:8px; border:1px solid #e2e8f0; grid-column:span 2;">
          <div style="font-size:11px; color:#64748b;">Saha xG / xGA (Son {t_saha.get('mac_adet', 0)} Maç)</div>
          <div style="font-size:14px; font-weight:700; color:#0369a1;">{t_saha_xg} / {t_saha_xga}</div>
        </div>
      </div>
    </div>
    """

  def kriter_kutusu(kod, ad, deger, span_iki=False):
    span_style = (
        "grid-column:span 2; background:#eff6ff; border-color:#93c5fd;"
        if span_iki
        else ""
    )
    return f"""
    <div style="background:#ffffff; border:1px solid #e2e8f0; border-radius:10px; padding:10px; display:flex; flex-direction:column; justify-content:space-between; {span_style}">
      <div style="font-size:11px; font-weight:700; color:#2563eb;">{kod}</div>
      <div style="font-size:12px; color:#475569; margin:3px 0;">{ad}</div>
      <div style="font-size:16px; font-weight:800; color:#0f172a;">{deger}</div>
    </div>
    """

  html_cikti = f"""
  <div style="font-family:-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
    <div style="background:linear-gradient(135deg, #0f172a, #1e293b); color:#ffffff; border-radius:14px; padding:16px; margin-bottom:14px;">
      <div style="font-size:12px; color:#94a3b8; margin-bottom:4px;">🏆 {lig_adi} • 🕒 {mac_zamani}</div>
      <div style="font-size:18px; font-weight:800; letter-spacing:0.2px;">🏠 {ev_adi} <span style="color:#38bdf8;">vs</span> ✈️ {dep_adi}</div>
    </div>

    <div style="font-size:14px; font-weight:700; margin:10px 0 6px 2px;">📋 Saha Performans Kartları</div>
    {stat_karti(f"🏠 Ev: {ev_adi}", "İç Saha", ev_saha)}
    {stat_karti(f"✈️ Dep: {dep_adi}", "Dış Saha", dep_saha)}

    <div style="font-size:14px; font-weight:700; margin:14px 0 8px 2px;">📊 Seçili Analiz Matrisi</div>
    <div style="display:grid; grid-template-columns:repeat(2, 1fr); gap:8px;">
      {kriter_kutusu("K3", "Ev xG – Dep xGA", k3)}
      {kriter_kutusu("K7", "Ev Gol – Dep Yeme", k7)}
      {kriter_kutusu("K4", "Dep xG – Ev xGA", k4)}
      {kriter_kutusu("K8", "Dep Gol – Ev Yeme", k8)}
      {kriter_kutusu("K3 + K4", "Toplam Beklenen Gol Kriteri (xG)", k3_k4_toplam)}
      {kriter_kutusu("K7 + K8", "Toplam Gol Kriteri", k7_k8_toplam)}
    </div>

    <div style="background:#f8fafc; border:1px solid #cbd5e1; border-radius:10px; padding:10px 12px; margin-top:10px; font-size:13px; font-weight:700; color:#0f172a; line-height:1.6;">
      <div>k3+k4 = {k3_k4_toplam}</div>
      <div>k7+k8 = {k7_k8_toplam}</div>
    </div>
  </div>
  """
  return "ok", html_cikti

def onaylanan_mac_verilerini_getir(mac_bilgi, max_saha_mac=SAHA_MAC_SAYISI):
    ev_id = str(mac_bilgi["ev_id"])
    dep_id = str(mac_bilgi["dep_id"])
    match_details = {}

    _chromium_kurulum_kontrol()

    with sync_playwright() as p:
        browser = _browser_baslat(p)
        context = browser.new_context(locale="tr-TR", timezone_id="Europe/Istanbul")
        page = context.new_page()

        def on_detail_resp(resp):
            if resp.status == 200 and "matchDetails" in resp.url:
                m = re.search(r"matchId=(\d+)", resp.url)
                if m:
                    try:
                        match_details[m.group(1)] = resp.json()
                    except Exception:
                        pass

        page.on("response", on_detail_resp)
        ev_maclari = _takim_fikstur_ve_detay_cek(
            page, ev_id, ev_mi_durumu=True, saha_adet=max_saha_mac, match_details=match_details
        )
        dep_maclari = _takim_fikstur_ve_detay_cek(
            page, dep_id, ev_mi_durumu=False, saha_adet=max_saha_mac, match_details=match_details
        )
        browser.close()

    ev_saha = _saha_ozeti_hesapla_colab(ev_maclari, ev_id, match_details)
    dep_saha = _saha_ozeti_hesapla_colab(dep_maclari, dep_id, match_details)

    if not ev_saha or not dep_saha:
        return None

    k3 = round((ev_saha.get("xg_ort", 0) + dep_saha.get("xga_ort", 0)) / 2.0, 2)
    k7 = round((ev_saha.get("atilan_ort", 0) + dep_saha.get("yenilen_ort", 0)) / 2.0, 2)
    k4 = round((dep_saha.get("xg_ort", 0) + ev_saha.get("xga_ort", 0)) / 2.0, 2)
    k8 = round((dep_saha.get("atilan_ort", 0) + ev_saha.get("yenilen_ort", 0)) / 2.0, 2)

    return {
        "k3": k3,
        "k4": k4,
        "k7": k7,
        "k8": k8,
        "k3_k4": round(k3 + k4, 2),
        "k7_k8": round(k7 + k8, 2),
    }


if __name__ == "__main__":
  q = sys.argv[1] if len(sys.argv) > 1 else "Galatasaray"
  d, msg, adaylar = takim_aday_maclarini_getir(q, limit=5)
  if d != "ok":
    print(msg)
  else:
    print(json.dumps(adaylar, ensure_ascii=False, indent=2))
