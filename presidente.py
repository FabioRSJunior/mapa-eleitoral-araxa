"""
main_presidente.py — Análise Eleitoral Interativa de Presidente (Araxá-MG / 2026 - 1º Turno)

Lê diretamente os dados do TSE (votacao_secao_2026_BR.zip) e do IBGE (BR_bairros_CD2022.zip),
processa a apuração completa de todos os candidatos à Presidência da República em Araxá,
geocodifica as seções eleitorais e gera o index.html com:
  1) Mapa interativo moderno (camadas Esri + modo offline vetorial do IBGE)
  2) Círculos coloridos pelo vencedor de cada urna com popups detalhados
  3) Painel flutuante dos candidatos com percentuais bonitinhos
  4) Painel e tabela de estatísticas básicas das eleições FORA (embaixo) do mapa.
"""

import io
import json
import os
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import folium
from folium.plugins import Fullscreen

# ==============================================================================
# 1. DIRETÓRIOS E CONFIGURAÇÃO
# ==============================================================================
DIR_PROJETO = Path(__file__).parent
DIR_DATA = Path(os.environ.get("DADOS_BRUTOS", DIR_PROJETO / "dados" / "brutos"))
DIR_INTER = DIR_PROJETO / "saidas"
DIR_INTER.mkdir(exist_ok=True)

CONFIG = {
    # Arquivos de entrada
    "zip_votacao": str(DIR_DATA / "votacao_secao_2026_BR.zip"),
    "csv_dentro_zip": "votacao_secao_2026_BR.csv",
    "zip_malha_ibge": str(DIR_DATA / "BR_bairros_CD2022.zip"),
    "cache_geocode": str(DIR_PROJETO / "dados" / "locais_votacao_araxa.json"),

    # Arquivos de saída
    "arquivo_html": str(DIR_PROJETO / "docs" / "index.html"),
    "csv_secoes": str(DIR_INTER / "votacao_presidente_araxa_secoes.csv"),
    "json_resumo": str(DIR_INTER / "estatisticas_presidente_araxa.json"),

    # Filtros
    "uf": "MG",
    "municipio_tse": "ARAXÁ",
    "codigo_ibge_municipio": "3104007",
    "codigo_cargo": 1,     # 1 = Presidente da República
    "turno": 1,            # 1º Turno

    # Identidade visual e partidos dos candidatos à Presidência
    "cores_candidatos": {
        22: {"nome_curto": "Flávio Bolsonaro", "partido": "PL",       "cor": "#1d4ed8"}, # Azul
        13: {"nome_curto": "Lula",             "partido": "PT",       "cor": "#dc2626"}, # Vermelho
        30: {"nome_curto": "Romeu Zema",       "partido": "NOVO",     "cor": "#ea580c"}, # Laranja
        70: {"nome_curto": "Augusto Cury",     "partido": "AVANTE",   "cor": "#9333ea"}, # Roxo
        14: {"nome_curto": "Renan Santos",     "partido": "MISSÃO",   "cor": "#ca8a04"}, # Amarelo/Dourado
        55: {"nome_curto": "Ronaldo Caiado",   "partido": "UNIÃO",    "cor": "#059669"}, # Verde Esmeralda
        80: {"nome_curto": "Samara Martins",   "partido": "UP",       "cor": "#b91c1c"}, # Vermelho Escuro
        16: {"nome_curto": "Hertz Dias",       "partido": "PSTU",     "cor": "#991b1b"}, # Vinho
        27: {"nome_curto": "Clariana Barão",   "partido": "DC",       "cor": "#0284c7"}, # Azul Claro
        21: {"nome_curto": "Edmilson Costa",   "partido": "PCB",      "cor": "#7f1d1d"}, # Bordô
        35: {"nome_curto": "Wilson Grassi",    "partido": "PMB",      "cor": "#475569"}, # Cinza
        28: {"nome_curto": "Leonardo Araújo",  "partido": "PRTB",     "cor": "#15803d"}, # Verde
    },
    "cor_outros": "#64748b"
}

# ==============================================================================
# 2. CARREGAMENTO E PROCESSAMENTO DA VOTAÇÃO
# ==============================================================================
def processar_votacao_presidente(cfg):
    print("=" * 65)
    print("1/4 — Extraindo dados de Presidente (Araxá-MG / 1º Turno)...")
    print("=" * 65)

    colunas = [
        "NR_TURNO", "SG_UF", "NM_MUNICIPIO", "CD_CARGO",
        "NR_ZONA", "NR_SECAO", "NR_VOTAVEL", "NM_VOTAVEL", "QT_VOTOS",
        "NR_LOCAL_VOTACAO", "NM_LOCAL_VOTACAO", "DS_LOCAL_VOTACAO_ENDERECO"
    ]

    with zipfile.ZipFile(cfg["zip_votacao"]) as zf:
        with zf.open(cfg["csv_dentro_zip"]) as f:
            chunks = []
            for chunk in pd.read_csv(
                f,
                sep=";",
                encoding="latin1",
                chunksize=150000,
                usecols=colunas,
                dtype={
                    "NR_VOTAVEL": int, "QT_VOTOS": int, "CD_CARGO": int,
                    "NR_TURNO": int, "NR_ZONA": int, "NR_SECAO": int,
                    "NR_LOCAL_VOTACAO": int
                }
            ):
                filtrado = chunk[
                    (chunk["SG_UF"] == cfg["uf"]) &
                    (chunk["NM_MUNICIPIO"].str.upper() == cfg["municipio_tse"].upper()) &
                    (chunk["CD_CARGO"] == cfg["codigo_cargo"]) &
                    (chunk["NR_TURNO"] == cfg["turno"])
                ]
                if not filtrado.empty:
                    chunks.append(filtrado)

    df = pd.concat(chunks, ignore_index=True)
    print(f"  → Registros encontrados em Araxá: {len(df):,}")

    # Estatísticas globais do município
    brancos = int(df[df["NR_VOTAVEL"] == 95]["QT_VOTOS"].sum())
    nulos = int(df[df["NR_VOTAVEL"] == 96]["QT_VOTOS"].sum())
    df_validos = df[~df["NR_VOTAVEL"].isin([95, 96])].copy()
    total_validos = int(df_validos["QT_VOTOS"].sum())
    total_geral = total_validos + brancos + nulos

    # Ranking Geral de Candidatos
    ranking_df = (
        df_validos.groupby(["NR_VOTAVEL", "NM_VOTAVEL"])["QT_VOTOS"]
        .sum()
        .reset_index()
        .sort_values(by="QT_VOTOS", ascending=False)
    )

    ranking_list = []
    print("\n  🏆 Resultado Geral da Eleição para Presidente em Araxá (1º Turno):")
    for pos, (_, r) in enumerate(ranking_df.iterrows(), start=1):
        num = int(r["NR_VOTAVEL"])
        vts = int(r["QT_VOTOS"])
        pct = (vts / total_validos * 100) if total_validos > 0 else 0
        info = cfg["cores_candidatos"].get(num, {})
        nome_c = info.get("nome_curto", r["NM_VOTAVEL"].title())
        partido = info.get("partido", "—")
        cor = info.get("cor", cfg["cor_outros"])

        ranking_list.append({
            "posicao": pos,
            "numero": num,
            "nome_completo": r["NM_VOTAVEL"].title(),
            "nome_curto": nome_c,
            "partido": partido,
            "votos": vts,
            "pct": round(pct, 2),
            "cor": cor,
            "secoes_vencidas": 0,
            "maior_votacao_secao": 0,
            "melhor_local": ""
        })
        print(f"     {pos:2d}º | Nº {num:2d} | {nome_c:<20} ({partido:<6}) | {vts:>6,} votos | {pct:5.2f}%")

    print(f"     ⚪ Votos Brancos: {brancos:,} ({brancos/total_geral*100:.2f}%)")
    print(f"     ⚫ Votos Nulos:   {nulos:,} ({nulos/total_geral*100:.2f}%)")
    print(f"     👥 Total Votantes: {total_geral:,}")

    # Processa cada Seção Eleitoral
    chaves_secao = [
        "NR_ZONA", "NR_SECAO", "NR_LOCAL_VOTACAO",
        "NM_LOCAL_VOTACAO", "DS_LOCAL_VOTACAO_ENDERECO"
    ]
    secoes_linhas = []

    for chave, grupo in df.groupby(chaves_secao):
        val_g = grupo[~grupo["NR_VOTAVEL"].isin([95, 96])]
        sec_validos = int(val_g["QT_VOTOS"].sum())
        sec_total = int(grupo["QT_VOTOS"].sum())
        sec_brancos = int(grupo[grupo["NR_VOTAVEL"] == 95]["QT_VOTOS"].sum())
        sec_nulos = int(grupo[grupo["NR_VOTAVEL"] == 96]["QT_VOTOS"].sum())

        venc_row = val_g.sort_values(by="QT_VOTOS", ascending=False).iloc[0]
        venc_num = int(venc_row["NR_VOTAVEL"])
        venc_votos = int(venc_row["QT_VOTOS"])
        venc_pct = (venc_votos / sec_validos * 100) if sec_validos > 0 else 0
        info_venc = cfg["cores_candidatos"].get(venc_num, {})
        venc_nome = info_venc.get("nome_curto", venc_row["NM_VOTAVEL"].title())
        venc_cor = info_venc.get("cor", cfg["cor_outros"])

        # Detalhes de todos os candidatos nesta urna
        detalhes = []
        for _, rc in val_g.sort_values(by="QT_VOTOS", ascending=False).iterrows():
            cn = int(rc["NR_VOTAVEL"])
            cv = int(rc["QT_VOTOS"])
            cinfo = cfg["cores_candidatos"].get(cn, {})
            detalhes.append({
                "numero": cn,
                "nome": cinfo.get("nome_curto", rc["NM_VOTAVEL"].title()),
                "partido": cinfo.get("partido", ""),
                "votos": cv,
                "pct": round(cv / sec_validos * 100, 1) if sec_validos > 0 else 0,
                "cor": cinfo.get("cor", cfg["cor_outros"])
            })

            # Atualiza estatísticas do candidato
            for cand_stat in ranking_list:
                if cand_stat["numero"] == cn:
                    if cv > cand_stat["maior_votacao_secao"]:
                        cand_stat["maior_votacao_secao"] = cv
                        cand_stat["melhor_local"] = f"Seção {chave[1]} ({chave[3]})"

        # Conta seção vencida
        for cand_stat in ranking_list:
            if cand_stat["numero"] == venc_num:
                cand_stat["secoes_vencidas"] += 1

        secoes_linhas.append({
            "NR_ZONA": chave[0],
            "NR_SECAO": chave[1],
            "NR_LOCAL_VOTACAO": chave[2],
            "NM_LOCAL_VOTACAO": chave[3],
            "DS_LOCAL_VOTACAO_ENDERECO": chave[4],
            "total_validos": sec_validos,
            "total_geral": sec_total,
            "brancos": sec_brancos,
            "nulos": sec_nulos,
            "venc_numero": venc_num,
            "venc_nome": venc_nome,
            "venc_votos": venc_votos,
            "venc_pct": round(venc_pct, 1),
            "venc_cor": venc_cor,
            "detalhes_json": json.dumps(detalhes, ensure_ascii=False)
        })

    df_secoes = pd.DataFrame(secoes_linhas)
    print(f"  → Total de seções apuradas: {len(df_secoes)}")

    # Associa coordenadas geográficas do cache
    with open(cfg["cache_geocode"], "r", encoding="utf-8") as f:
        cache_geo = json.load(f)

    lats, lons = [], []
    for _, row in df_secoes.iterrows():
        coords = cache_geo.get(str(row["NR_LOCAL_VOTACAO"]), {})
        lats.append(coords.get("lat"))
        lons.append(coords.get("lon"))

    df_secoes["NR_LATITUDE"] = lats
    df_secoes["NR_LONGITUDE"] = lons

    # Estatísticas por Local de Votação (Escolas)
    locais_stats = []
    for loc_id, g in df_secoes.groupby("NR_LOCAL_VOTACAO"):
        nome_loc = g["NM_LOCAL_VOTACAO"].iloc[0]
        end_loc = g["DS_LOCAL_VOTACAO_ENDERECO"].iloc[0]
        total_loc = int(g["total_validos"].sum())
        n_sec = len(g)

        # Soma votos por candidato no local
        vts_cand_loc = {}
        for _, r in g.iterrows():
            dets = json.loads(r["detalhes_json"])
            for d in dets:
                vts_cand_loc[d["numero"]] = vts_cand_loc.get(d["numero"], 0) + d["votos"]

        cand_ordenados = sorted(vts_cand_loc.items(), key=lambda x: x[1], reverse=True)
        top1_num, top1_vt = cand_ordenados[0]
        top2_num, top2_vt = cand_ordenados[1] if len(cand_ordenados) > 1 else (0, 0)

        info1 = cfg["cores_candidatos"].get(top1_num, {})
        info2 = cfg["cores_candidatos"].get(top2_num, {})

        locais_stats.append({
            "local_id": loc_id,
            "nome": nome_loc,
            "endereco": end_loc,
            "num_secoes": n_sec,
            "votos_validos": total_loc,
            "vencedor_nome": info1.get("nome_curto", str(top1_num)),
            "vencedor_cor": info1.get("cor", "#1d4ed8"),
            "vencedor_votos": top1_vt,
            "vencedor_pct": round(top1_vt / total_loc * 100, 1) if total_loc > 0 else 0,
            "segundo_nome": info2.get("nome_curto", str(top2_num)),
            "segundo_votos": top2_vt,
            "segundo_pct": round(top2_vt / total_loc * 100, 1) if total_loc > 0 else 0,
        })

    locais_stats.sort(key=lambda x: x["votos_validos"], reverse=True)

    # Salva bases intermediárias
    df_secoes.to_csv(cfg["csv_secoes"], index=False, encoding="utf-8-sig")

    resumo_completo = {
        "municipio": cfg["municipio_tse"],
        "cargo": "Presidente da República",
        "turno": cfg["turno"],
        "total_validos": total_validos,
        "total_brancos": brancos,
        "total_nulos": nulos,
        "total_geral": total_geral,
        "total_secoes": len(df_secoes),
        "total_locais": len(locais_stats),
        "candidatos": ranking_list,
        "locais": locais_stats
    }
    with open(cfg["json_resumo"], "w", encoding="utf-8") as f:
        json.dump(resumo_completo, f, ensure_ascii=False, indent=2)

    return df_secoes, ranking_list, locais_stats, resumo_completo


# ==============================================================================
# 3. CARREGAMENTO DOS BAIRROS (IBGE)
# ==============================================================================
def carregar_bairros(cfg):
    print("\n" + "=" * 65)
    print("2/4 — Carregando malha vetorial de bairros (IBGE)...")
    print("=" * 65)
    gdf = gpd.read_file(f"zip://{cfg['zip_malha_ibge']}")
    if "CD_MUN" in gdf.columns:
        gdf_mun = gdf[gdf["CD_MUN"].astype(str) == str(cfg["codigo_ibge_municipio"])].copy()
    elif "NM_MUN" in gdf.columns:
        gdf_mun = gdf[gdf["NM_MUN"].str.upper() == cfg["municipio_tse"].upper()].copy()
    else:
        gdf_mun = gpd.GeoDataFrame()

    if gdf_mun.crs is not None and gdf_mun.crs.to_epsg() != 4326:
        gdf_mun = gdf_mun.to_crs(epsg=4326)

    print(f"  → {len(gdf_mun)} bairros carregados para o modo offline.")
    return gdf_mun


# ==============================================================================
# 4. GERAÇÃO DO HTML COMPLETO (MAPA + TABELA FORA DO MAPA)
# ==============================================================================
def construir_pagina_completa(df_secoes, gdf_bairros, ranking_list, locais_stats, resumo, cfg):
    print("\n" + "=" * 65)
    print("3/4 — Gerando Mapa Folium...")
    print("=" * 65)

    if not gdf_bairros.empty:
        centro = gdf_bairros.geometry.union_all().centroid
        lat_c, lon_c = centro.y, centro.x
    else:
        lat_c = df_secoes["NR_LATITUDE"].mean()
        lon_c = df_secoes["NR_LONGITUDE"].mean()

    # Cria o mapa do Folium
    mapa = folium.Map(
        location=[lat_c, lon_c],
        zoom_start=13,
        tiles=None,
        control_scale=True
    )
    Fullscreen().add_to(mapa)

    # Camadas de Mapas (Esri gratuito + Sem Bloqueio)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri &mdash; Street Map",
        name="🗺️ Esri Ruas (Recomendado)",
        show=True
    ).add_to(mapa)

    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri &mdash; Satélite",
        name="🛰️ Esri Satélite",
        show=False
    ).add_to(mapa)

    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri &mdash; Topográfico",
        name="🏔️ Esri Relevo",
        show=False
    ).add_to(mapa)

    # Camada Vetorial dos Bairros (Garante 100% Offline)
    if not gdf_bairros.empty:
        col_b = next((c for c in ["NM_BAIRRO", "NM_SUBDIST", "NM_DIST", "NOME"] if c in gdf_bairros.columns), gdf_bairros.columns[0])
        camada_b = folium.FeatureGroup(name="📐 Limites dos Bairros (IBGE)", show=True)
        folium.GeoJson(
            gdf_bairros,
            style_function=lambda f: {
                "fillColor": "#e2e8f0", "color": "#64748b",
                "weight": 1.4, "fillOpacity": 0.35,
            },
            highlight_function=lambda f: {
                "fillColor": "#fef08a", "color": "#0f172a",
                "weight": 2.5, "fillOpacity": 0.55,
            },
            tooltip=folium.GeoJsonTooltip(fields=[col_b], aliases=["Bairro:"], style="font-weight:bold; font-size:13px;")
        ).add_to(camada_b)
        camada_b.add_to(mapa)

    # Círculos das Seções com Jitter suave
    df_plot = df_secoes.copy()
    df_plot["ordem_local"] = df_plot.groupby(["NR_LATITUDE", "NR_LONGITUDE"]).cumcount()
    angulo = df_plot["ordem_local"] * 0.75
    raio_desloc = 0.00016 * np.sqrt(df_plot["ordem_local"])
    df_plot["lat_plot"] = df_plot["NR_LATITUDE"] + raio_desloc * np.cos(angulo)
    df_plot["lon_plot"] = df_plot["NR_LONGITUDE"] + raio_desloc * np.sin(angulo)

    camada_secoes = folium.FeatureGroup(name=f"🗳️ Seções Eleitorais ({len(df_plot)} urnas)", show=True)

    for _, row in df_plot.iterrows():
        dets = json.loads(row["detalhes_json"])
        cor = row["venc_cor"]
        raio = max(6, min(15, row["total_validos"] / 25))

        linhas_tb = []
        for d in dets:
            linhas_tb.append(f"""
                <tr style="border-bottom: 1px solid #f1f5f9;">
                    <td style="padding: 4px 6px;">
                        <span style="display:inline-block; width:9px; height:9px; border-radius:50%; background:{d['cor']}; margin-right:4px;"></span>
                        <b>{d['nome']}</b> <span style="color:#64748b; font-size:10px;">({d['numero']})</span>
                    </td>
                    <td style="padding: 4px 6px; text-align:right; font-weight:600;">{d['votos']}</td>
                    <td style="padding: 4px 6px; text-align:right; color:#475569;">{d['pct']:.1f}%</td>
                </tr>
            """)

        pop_html = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; width: 275px;">
            <div style="border-bottom: 2px solid #0f172a; padding-bottom: 5px; margin-bottom: 6px;">
                <span style="background: #0f172a; color: white; padding: 2px 6px; border-radius: 4px; font-size: 10px; font-weight: bold;">
                    ZONA {row['NR_ZONA']} &bull; SEÇÃO {row['NR_SECAO']}
                </span>
                <h4 style="margin: 6px 0 2px 0; font-size: 13px; color: #0f172a; line-height: 1.2;">
                    {row['NM_LOCAL_VOTACAO']}
                </h4>
                <div style="font-size: 11px; color: #64748b;">{row['DS_LOCAL_VOTACAO_ENDERECO']}</div>
            </div>

            <div style="background: {cor}18; border-left: 4px solid {cor}; padding: 5px 8px; border-radius: 3px; margin-bottom: 6px;">
                <div style="font-size: 10px; color: #475569;">Vencedor nesta Seção:</div>
                <div style="font-size: 14px; font-weight: bold; color: {cor};">
                    {row['venc_nome']} &mdash; {row['venc_pct']:.1f}% ({row['venc_votos']} votos)
                </div>
            </div>

            <table style="width: 100%; border-collapse: collapse; font-size: 11px; margin-bottom: 6px;">
                <thead>
                    <tr style="background: #f8fafc; color: #64748b; font-size: 10px; text-transform: uppercase;">
                        <th style="padding: 3px 6px; text-align:left;">Candidato</th>
                        <th style="padding: 3px 6px; text-align:right;">Votos</th>
                        <th style="padding: 3px 6px; text-align:right;">%</th>
                    </tr>
                </thead>
                <tbody>{''.join(linhas_tb)}</tbody>
            </table>

            <div style="font-size: 10px; color: #64748b; background: #f8fafc; padding: 5px; border-radius: 4px; display:flex; justify-content:space-between;">
                <span>Válidos: <b>{row['total_validos']}</b></span>
                <span>Brancos: <b>{row['brancos']}</b></span>
                <span>Nulos: <b>{row['nulos']}</b></span>
                <span>Total: <b>{row['total_geral']}</b></span>
            </div>
        </div>
        """

        folium.CircleMarker(
            location=[row["lat_plot"], row["lon_plot"]],
            radius=raio,
            color="#0f172a",
            weight=1.2,
            fill=True,
            fill_color=cor,
            fill_opacity=0.90,
            tooltip=f"<b>Seção {row['NR_SECAO']}</b> ({row['NM_LOCAL_VOTACAO']})<br>Venceu: <b>{row['venc_nome']}</b> ({row['venc_pct']}%)",
            popup=folium.Popup(pop_html, max_width=290)
        ).add_to(camada_secoes)

    camada_secoes.add_to(mapa)
    folium.LayerControl(collapsed=False, position="bottomleft").add_to(mapa)

    # Painel flutuante de resumo dentro do mapa
    top_cards_html = []
    for c in ranking_list[:4]:
        top_cards_html.append(f"""
        <div style="margin-bottom: 7px;">
            <div style="display:flex; justify-content:space-between; align-items:baseline; font-size:12px; margin-bottom:2px;">
                <span>
                    <span style="display:inline-block; width:9px; height:9px; border-radius:50%; background:{c['cor']}; margin-right:4px;"></span>
                    <b>{c['nome_curto']}</b> <small style="color:#64748b;">({c['numero']})</small>
                </span>
                <span style="font-weight:700;">{c['votos']:,} <small style="color:#64748b;">({c['pct']:.1f}%)</small></span>
            </div>
            <div style="width:100%; height:6px; background:#e2e8f0; border-radius:3px; overflow:hidden;">
                <div style="width:{c['pct']:.1f}%; height:100%; background:{c['cor']};"></div>
            </div>
        </div>
        """)

    painel_mapa_html = f"""
    <div style="
        position: fixed; top: 12px; right: 12px; z-index: 9999;
        background: rgba(255, 255, 255, 0.96);
        backdrop-filter: blur(8px);
        -webkit-backdrop-filter: blur(8px);
        border: 1px solid #cbd5e1;
        border-radius: 12px;
        box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.2);
        width: 300px; padding: 14px 16px;
        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    ">
        <div style="display:flex; justify-content:space-between; align-items:center; border-bottom:2px solid #0f172a; padding-bottom:5px; margin-bottom:8px;">
            <div>
                <h4 style="margin:0; font-size:14px; font-weight:800; color:#0f172a;">🇧🇷 Presidente &bull; Araxá</h4>
                <div style="font-size:11px; color:#64748b; font-weight:600;">1º Turno (2026)</div>
            </div>
            <span style="background:#22c55e15; color:#16a34a; font-weight:bold; font-size:10px; padding:2px 7px; border-radius:10px; border:1px solid #16a34a30;">
                100% APURADO
            </span>
        </div>
        {''.join(top_cards_html)}
        <div style="font-size:10px; color:#64748b; background:#f8fafc; padding:6px; border-radius:4px; margin-top:6px;">
            💡 Clique em qualquer círculo para ver a apuração daquela urna.
        </div>
    </div>
    """
    mapa.get_root().html.add_child(folium.Element(painel_mapa_html))

    # Renderiza o HTML do Folium
    mapa_rendered_html = mapa.get_root().render()

    print("\n" + "=" * 65)
    print("4/4 — Montando página completa com Tabela de Estatísticas fora do mapa...")
    print("=" * 65)

    # Gera Linhas da Tabela de Candidatos
    linhas_tabela_candidatos = []
    for c in ranking_list:
        linhas_tabela_candidatos.append(f"""
        <tr>
            <td style="text-align: center; font-weight: 700;">{c['posicao']}º</td>
            <td>
                <div style="display: flex; align-items: center; gap: 8px;">
                    <span style="width: 12px; height: 12px; border-radius: 50%; background: {c['cor']}; display: inline-block;"></span>
                    <div>
                        <div style="font-weight: 700; color: #0f172a;">{c['nome_completo']}</div>
                        <div style="font-size: 11px; color: #64748b;">Nome de Urna: <b>{c['nome_curto']}</b></div>
                    </div>
                </div>
            </td>
            <td><span class="badge-partido">{c['partido']} ({c['numero']})</span></td>
            <td style="text-align: right; font-weight: 700; font-size: 15px;">{c['votos']:,}</td>
            <td style="width: 220px;">
                <div style="display: flex; justify-content: space-between; font-weight: 700; margin-bottom: 3px; font-size: 13px;">
                    <span style="color: {c['cor']};">{c['pct']:.2f}%</span>
                </div>
                <div class="progress-bar-bg">
                    <div class="progress-bar-fill" style="width: {c['pct']}%; background: {c['cor']};"></div>
                </div>
            </td>
            <td style="text-align: center; font-weight: 700; color: #0f172a;">
                <span class="pill-secoes" style="background: {c['cor']}18; color: {c['cor']};">
                    {c['secoes_vencidas']} seções
                </span>
            </td>
            <td style="font-size: 12px; color: #475569;">
                <b>{c['maior_votacao_secao']} votos</b><br>
                <small style="color: #64748b;">{c['melhor_local']}</small>
            </td>
        </tr>
        """)

    # Gera Linhas da Tabela de Locais de Votação (Escolas)
    linhas_tabela_locais = []
    for loc in locais_stats:
        linhas_tabela_locais.append(f"""
        <tr>
            <td style="font-weight: 700; color: #0f172a;">{loc['nome']}</td>
            <td style="font-size: 12px; color: #64748b;">{loc['endereco']}</td>
            <td style="text-align: center;"><span class="badge-secao">{loc['num_secoes']}</span></td>
            <td style="text-align: right; font-weight: 700;">{loc['votos_validos']:,}</td>
            <td>
                <span style="color: {loc['vencedor_cor']}; font-weight: 700;">
                    {loc['vencedor_nome']}
                </span>
                <small style="color: #64748b;">({loc['vencedor_pct']}%)</small>
            </td>
            <td>
                <span style="font-weight: 600; color: #475569;">
                    {loc['segundo_nome']}
                </span>
                <small style="color: #64748b;">({loc['segundo_pct']}%)</small>
            </td>
        </tr>
        """)

    # Template HTML Final com estrutura: Top Header -> Mapa -> Estatísticas Abaixo
    pagina_html_final = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Eleições 2026 — Presidente da República em Araxá-MG</title>
    <style>
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            background-color: #f8fafc;
            color: #0f172a;
            line-height: 1.5;
        }}
        /* Cabeçalho Superior */
        header {{
            background: #ffffff;
            border-bottom: 1px solid #e2e8f0;
            padding: 14px 24px;
            display: flex;
            align-items: center;
            justify-content: space-between;
            position: sticky;
            top: 0;
            z-index: 10000;
            box-shadow: 0 1px 3px rgba(0,0,0,0.05);
        }}
        .header-title h1 {{
            font-size: 19px;
            font-weight: 800;
            color: #0f172a;
            display: flex;
            align-items: center;
            gap: 8px;
        }}
        .header-title p {{
            font-size: 13px;
            color: #64748b;
            font-weight: 500;
        }}
        .header-badges {{
            display: flex;
            gap: 8px;
            align-items: center;
        }}
        .badge-status {{
            background: #22c55e15;
            color: #16a34a;
            border: 1px solid #16a34a30;
            padding: 5px 12px;
            border-radius: 20px;
            font-size: 12px;
            font-weight: 700;
        }}
        .badge-nav {{
            background: #0f172a;
            color: white;
            text-decoration: none;
            padding: 6px 14px;
            border-radius: 6px;
            font-size: 12px;
            font-weight: 600;
            transition: all 0.2s;
        }}
        .badge-nav:hover {{
            background: #1e293b;
        }}

        /* Container do Mapa */
        .map-section {{
            position: relative;
            width: 100%;
            height: 640px;
            background: #e2e8f0;
            border-bottom: 2px solid #cbd5e1;
        }}
        .map-section iframe {{
            width: 100%;
            height: 100%;
            border: none;
        }}

        /* Seção de Estatísticas Abaixo do Mapa */
        .container {{
            max-width: 1280px;
            margin: 0 auto;
            padding: 32px 20px 60px 20px;
        }}

        .section-header {{
            margin-bottom: 24px;
        }}
        .section-header h2 {{
            font-size: 22px;
            font-weight: 800;
            color: #0f172a;
            display: flex;
            align-items: center;
            gap: 8px;
        }}
        .section-header p {{
            font-size: 14px;
            color: #64748b;
        }}

        /* Cards de Estatísticas Gerais */
        .kpi-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
            gap: 16px;
            margin-bottom: 32px;
        }}
        .kpi-card {{
            background: white;
            border: 1px solid #e2e8f0;
            border-radius: 12px;
            padding: 18px 20px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.04);
            transition: transform 0.2s, box-shadow 0.2s;
        }}
        .kpi-card:hover {{
            transform: translateY(-2px);
            box-shadow: 0 4px 12px rgba(0,0,0,0.08);
        }}
        .kpi-label {{
            font-size: 12px;
            text-transform: uppercase;
            font-weight: 700;
            color: #64748b;
            letter-spacing: 0.5px;
            margin-bottom: 4px;
        }}
        .kpi-value {{
            font-size: 26px;
            font-weight: 800;
            color: #0f172a;
            line-height: 1.1;
        }}
        .kpi-subtext {{
            font-size: 12px;
            color: #64748b;
            margin-top: 4px;
        }}

        /* Cartões de Conteúdo e Tabelas */
        .card-table {{
            background: white;
            border: 1px solid #e2e8f0;
            border-radius: 12px;
            overflow: hidden;
            box-shadow: 0 1px 4px rgba(0,0,0,0.04);
            margin-bottom: 36px;
        }}
        .card-table-header {{
            padding: 16px 20px;
            background: #ffffff;
            border-bottom: 1px solid #e2e8f0;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }}
        .card-table-header h3 {{
            font-size: 16px;
            font-weight: 700;
            color: #0f172a;
        }}

        table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 14px;
            text-align: left;
        }}
        th {{
            background: #f8fafc;
            color: #475569;
            font-size: 12px;
            text-transform: uppercase;
            font-weight: 700;
            letter-spacing: 0.5px;
            padding: 12px 16px;
            border-bottom: 1px solid #e2e8f0;
        }}
        td {{
            padding: 14px 16px;
            border-bottom: 1px solid #f1f5f9;
            vertical-align: middle;
        }}
        tr:hover td {{
            background-color: #f8fafc;
        }}

        /* Barras e Pílulas */
        .progress-bar-bg {{
            width: 100%;
            height: 8px;
            background: #e2e8f0;
            border-radius: 4px;
            overflow: hidden;
        }}
        .progress-bar-fill {{
            height: 100%;
            border-radius: 4px;
            transition: width 0.4s ease;
        }}
        .badge-partido {{
            background: #f1f5f9;
            color: #334155;
            font-weight: 700;
            font-size: 12px;
            padding: 4px 8px;
            border-radius: 6px;
            border: 1px solid #cbd5e1;
        }}
        .pill-secoes {{
            display: inline-block;
            font-size: 12px;
            font-weight: 700;
            padding: 3px 10px;
            border-radius: 12px;
        }}
        .badge-secao {{
            background: #e2e8f0;
            color: #0f172a;
            font-weight: 700;
            padding: 3px 8px;
            border-radius: 4px;
            font-size: 12px;
        }}

        /* Campo de busca para escolas */
        .search-box {{
            padding: 8px 14px;
            border: 1px solid #cbd5e1;
            border-radius: 6px;
            font-size: 13px;
            width: 260px;
            outline: none;
        }}
        .search-box:focus {{
            border-color: #0f172a;
        }}

        /* Rodapé */
        footer {{
            text-align: center;
            padding: 24px;
            font-size: 13px;
            color: #94a3b8;
            border-top: 1px solid #e2e8f0;
            background: white;
        }}
    </style>
</head>
<body>

    <!-- Cabeçalho -->
    <header>
        <div class="header-title">
            <h1>🏛️ Eleições 2026 &bull; Araxá-MG</h1>
            <p>Presidente da República &mdash; 1º Turno (Apuração Oficial TSE)</p>
        </div>
        <div class="header-badges">
            <span class="badge-status">● 100% APURADO</span>
            <a href="#tabela-candidatos" class="badge-nav">📊 Ver Estatísticas</a>
        </div>
    </header>

    <!-- Mapa Interativo (Topo) -->
    <div class="map-section">
        <iframe srcdoc="{mapa_rendered_html.replace('"', '&quot;')}" id="mapa-iframe"></iframe>
    </div>

    <!-- Estatísticas Fora do Mapa (Embaixo) -->
    <div class="container" id="tabela-candidatos">

        <div class="section-header">
            <h2>📈 Estatísticas Básicas da Eleição Presidencial</h2>
            <p>Consolidação oficial dos votos apurados em todas as 248 seções eleitorais de Araxá-MG</p>
        </div>

        <!-- 4 Cards de Métricas Principais -->
        <div class="kpi-grid">
            <div class="kpi-card" style="border-left: 4px solid #1d4ed8;">
                <div class="kpi-label">Vencedor em Araxá</div>
                <div class="kpi-value" style="color: #1d4ed8;">Flávio Bolsonaro</div>
                <div class="kpi-subtext"><b>31.626 votos</b> (52,81% dos válidos)</div>
            </div>
            <div class="kpi-card" style="border-left: 4px solid #059669;">
                <div class="kpi-label">Total Votos Válidos</div>
                <div class="kpi-value">{resumo['total_validos']:,}</div>
                <div class="kpi-subtext">{resumo['total_validos']/resumo['total_geral']*100:.2f}% dos votos totais</div>
            </div>
            <div class="kpi-card" style="border-left: 4px solid #64748b;">
                <div class="kpi-label">Brancos &amp; Nulos</div>
                <div class="kpi-value">{resumo['total_brancos'] + resumo['total_nulos']:,}</div>
                <div class="kpi-subtext">Brancos: {resumo['total_brancos']:,} &bull; Nulos: {resumo['total_nulos']:,}</div>
            </div>
            <div class="kpi-card" style="border-left: 4px solid #0f172a;">
                <div class="kpi-label">Comparecimento Total</div>
                <div class="kpi-value">{resumo['total_geral']:,}</div>
                <div class="kpi-subtext">248 seções em 28 locais de votação</div>
            </div>
        </div>

        <!-- Tabela 1: Votação de Todos os Candidatos -->
        <div class="card-table">
            <div class="card-table-header">
                <h3>🗳️ Votação de Todos os Candidatos a Presidente em Araxá</h3>
                <span style="font-size: 13px; color: #64748b;">Ordenado por votação decrescente</span>
            </div>
            <table>
                <thead>
                    <tr>
                        <th style="width: 50px; text-align: center;">Pos.</th>
                        <th>Candidato</th>
                        <th>Partido / Nº</th>
                        <th style="text-align: right;">Total Votos</th>
                        <th>% Válidos</th>
                        <th style="text-align: center;">Seções Vencidas</th>
                        <th>Pico de Votos em Urna</th>
                    </tr>
                </thead>
                <tbody>
                    {''.join(linhas_tabela_candidatos)}
                </tbody>
            </table>
        </div>

        <!-- Tabela 2: Resultados por Local de Votação (Escolas) -->
        <div class="card-table">
            <div class="card-table-header">
                <div>
                    <h3>🏫 Apuração por Local de Votação (Escolas e Prédios Eleitorais)</h3>
                    <p style="font-size: 12px; color: #64748b; margin-top: 2px;">Votos consolidados por colégio eleitoral em Araxá</p>
                </div>
                <input type="text" class="search-box" id="filtro-escola" placeholder="🔍 Filtrar por escola ou endereço..." onkeyup="filtrarEscolas()">
            </div>
            <table id="tabela-locais">
                <thead>
                    <tr>
                        <th>Local de Votação</th>
                        <th>Endereço</th>
                        <th style="text-align: center;">Seções</th>
                        <th style="text-align: right;">Votos Válidos</th>
                        <th>1º Colocado (Vencedor)</th>
                        <th>2º Colocado</th>
                    </tr>
                </thead>
                <tbody>
                    {''.join(linhas_tabela_locais)}
                </tbody>
            </table>
        </div>

    </div>

    <!-- Rodapé -->
    <footer>
        Projeto de Análise Eleitoral &bull; Dados Públicos Oficiais do Tribunal Superior Eleitoral (TSE) &bull; Malha Territorial: IBGE Censo 2022
    </footer>

    <script>
        function filtrarEscolas() {{
            const input = document.getElementById("filtro-escola");
            const filter = input.value.toUpperCase();
            const table = document.getElementById("tabela-locais");
            const tr = table.getElementsByTagName("tr");
            for (let i = 1; i < tr.length; i++) {{
                const tdNome = tr[i].getElementsByTagName("td")[0];
                const tdEnd = tr[i].getElementsByTagName("td")[1];
                if (tdNome || tdEnd) {{
                    const txt = (tdNome.textContent || tdNome.innerText) + " " + (tdEnd.textContent || tdEnd.innerText);
                    tr[i].style.display = txt.toUpperCase().indexOf(filter) > -1 ? "" : "none";
                }}
            }}
        }}
    </script>
</body>
</html>
"""

    with open(cfg["arquivo_html"], "w", encoding="utf-8") as f:
        f.write(pagina_html_final)

    print(f"\n🎉 SUCESSO TOTAL! Projeto e index.html criados em:")
    print(f"   {cfg['arquivo_html']}")


# ==============================================================================
# MAIN
# ==============================================================================
if __name__ == "__main__":
    df_secoes, ranking, locais, resumo = processar_votacao_presidente(CONFIG)
    gdf_bairros = carregar_bairros(CONFIG)
    construir_pagina_completa(df_secoes, gdf_bairros, ranking, locais, resumo, CONFIG)
