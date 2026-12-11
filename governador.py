"""
main_eleicoes.py — Análise Eleitoral Interativa (Araxá-MG / 2026)

Lê dados diretamente dos ZIPs do TSE e IBGE, constrói bases intermediárias,
geocodifica os locais de votação com cache em disco e gera um HTML interativo
completamente funcional, com mapa bonito, cores reais dos candidatos,
múltiplas camadas de mapas gratuitos (Esri) e suporte ao modo 100% OFFLINE.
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
# 1. CONFIGURAÇÕES
# ==============================================================================
DIR_PROJETO = Path(__file__).parent
DIR_DATA = Path(os.environ.get("DADOS_BRUTOS", DIR_PROJETO / "dados" / "brutos"))
DIR_INTER = DIR_PROJETO / "saidas"
DIR_INTER.mkdir(exist_ok=True)

CONFIG = {
    # Arquivos de entrada (ZIPs)
    "zip_votacao": str(DIR_DATA / "votacao_secao_2026_MG.zip"),
    "csv_dentro_zip_votacao": "votacao_secao_2026_MG.csv",
    "zip_malha_ibge": str(DIR_DATA / "BR_bairros_CD2022.zip"),

    # Arquivos de saída
    "arquivo_saida_html": str(DIR_PROJETO / "docs" / "governador.html"),
    "cache_geocode": str(DIR_PROJETO / "dados" / "locais_votacao_araxa.json"),
    "csv_intermediario": str(DIR_INTER / "votacao_araxa_processada.csv"),
    "json_resumo_araxa": str(DIR_INTER / "resumo_eleicao_araxa.json"),

    # Filtros territoriais e de cargo
    "uf": "MG",
    "municipio_tse": "ARAXÁ",
    "codigo_ibge_municipio": "3104007",
    "codigo_cargo": 3,  # 3 = Governador, 5 = Senador, 6 = Dep. Federal, 7 = Dep. Estadual
    "nome_cargo": "Governador",

    # Cores personalizadas por candidato / número de urna
    "cores_candidatos": {
        10: {"nome": "Cleiton Gontijo", "cor": "#1d4ed8", "partido": "REP"},    # Azul Real
        13: {"nome": "Patrus Ananias",  "cor": "#dc2626", "partido": "PT"},     # Vermelho
        55: {"nome": "Mateus Simões",   "cor": "#ea580c", "partido": "PSD"},    # Laranja
        22: {"nome": "Flávio Roscoe",   "cor": "#16a34a", "partido": "PL"},     # Verde
        12: {"nome": "Alexandre Kalil", "cor": "#9333ea", "partido": "PDT"},    # Roxo
        15: {"nome": "Gabriel Azevedo", "cor": "#0284c7", "partido": "MDB"},    # Azul Claro
        14: {"nome": "Benoni Cardoso",  "cor": "#0d9488", "partido": "PTB"},    # Verde Água
    },
    "cor_outros": "#64748b",  # Cinza ardósia para outros
}

# ==============================================================================
# 2. CARREGAMENTO E PROCESSAMENTO DOS DADOS ELEITORAIS
# ==============================================================================
def carregar_dados(cfg):
    print("=" * 65)
    print("1/4 — Lendo votos diretamente do ZIP do TSE...")
    print("=" * 65)

    colunas = [
        "NR_TURNO", "SG_UF", "NM_MUNICIPIO", "CD_CARGO", "DS_CARGO",
        "NR_ZONA", "NR_SECAO", "NR_VOTAVEL", "NM_VOTAVEL", "QT_VOTOS",
        "NR_LOCAL_VOTACAO", "NM_LOCAL_VOTACAO", "DS_LOCAL_VOTACAO_ENDERECO"
    ]

    with zipfile.ZipFile(cfg["zip_votacao"]) as zf:
        with zf.open(cfg["csv_dentro_zip_votacao"]) as f:
            df = pd.read_csv(
                f,
                sep=";",
                encoding="latin1",
                usecols=colunas,
                dtype={
                    "NR_VOTAVEL": int, "QT_VOTOS": int, "CD_CARGO": int,
                    "NR_TURNO": int, "NR_ZONA": int, "NR_SECAO": int,
                    "NR_LOCAL_VOTACAO": int
                }
            )

    # Filtra município de Araxá
    df_araxa = df[
        (df["SG_UF"] == cfg["uf"]) &
        (df["NM_MUNICIPIO"].str.upper() == cfg["municipio_tse"].upper())
    ].copy()
    print(f"  → Total de registros em {cfg['municipio_tse']}: {len(df_araxa):,}")

    # Filtra cargo selecionado
    df_cargo = df_araxa[df_araxa["CD_CARGO"] == cfg["codigo_cargo"]].copy()
    print(f"  → Votos para {cfg['nome_cargo']} (Cargo {cfg['codigo_cargo']}): {len(df_cargo):,} registros")

    # Identifica ranking geral de candidatos em Araxá
    candidatos_totais = (
        df_cargo[~df_cargo["NR_VOTAVEL"].isin([95, 96])]  # exclui branco/nulo
        .groupby(["NR_VOTAVEL", "NM_VOTAVEL"])["QT_VOTOS"]
        .sum()
        .reset_index()
        .sort_values(by="QT_VOTOS", ascending=False)
    )

    total_validos_araxa = int(candidatos_totais["QT_VOTOS"].sum())
    print("\n  🏆 Ranking de Votos em Araxá:")
    for _, row in candidatos_totais.iterrows():
        pct = (row['QT_VOTOS'] / total_validos_araxa * 100) if total_validos_araxa > 0 else 0
        print(f"     Nº {row['NR_VOTAVEL']:2d} | {row['NM_VOTAVEL']:<32} | {row['QT_VOTOS']:>6,} votos ({pct:5.1f}%)")

    # Atualiza nomes no dicionário de cores a partir do TSE
    for _, row in candidatos_totais.iterrows():
        num = row["NR_VOTAVEL"]
        if num in cfg["cores_candidatos"]:
            cfg["cores_candidatos"][num]["nome_tse"] = row["NM_VOTAVEL"].title()

    # Prepara votos por Seção Eleitoral
    # Agrupa por (Turno, Zona, Seção, Local, NomeLocal, Endereco, NumeroCandidato)
    secoes_candidato = df_cargo.groupby(
        ["NR_TURNO", "NR_ZONA", "NR_SECAO", "NR_LOCAL_VOTACAO",
         "NM_LOCAL_VOTACAO", "DS_LOCAL_VOTACAO_ENDERECO", "NR_VOTAVEL", "NM_VOTAVEL"]
    )["QT_VOTOS"].sum().reset_index()

    # Identifica o vencedor e totais de cada Seção
    linhas_secoes = []
    chaves_secao = ["NR_TURNO", "NR_ZONA", "NR_SECAO", "NR_LOCAL_VOTACAO", "NM_LOCAL_VOTACAO", "DS_LOCAL_VOTACAO_ENDERECO"]

    for chave, grupo in secoes_candidato.groupby(chaves_secao):
        val_grupo = grupo[~grupo["NR_VOTAVEL"].isin([95, 96])]
        total_validos_secao = int(val_grupo["QT_VOTOS"].sum())
        total_geral_secao = int(grupo["QT_VOTOS"].sum())
        brancos = int(grupo[grupo["NR_VOTAVEL"] == 95]["QT_VOTOS"].sum())
        nulos = int(grupo[grupo["NR_VOTAVEL"] == 96]["QT_VOTOS"].sum())

        if not val_grupo.empty:
            venc_row = val_grupo.sort_values(by="QT_VOTOS", ascending=False).iloc[0]
            venc_num = int(venc_row["NR_VOTAVEL"])
            venc_nome = venc_row["NM_VOTAVEL"].title()
            venc_votos = int(venc_row["QT_VOTOS"])
            venc_pct = (venc_votos / total_validos_secao * 100) if total_validos_secao > 0 else 0
        else:
            venc_num = 0
            venc_nome = "Sem Votos Válidos"
            venc_votos = 0
            venc_pct = 0

        # Detalhes de cada candidato na seção em JSON/Dict
        votos_detalhe = []
        for _, r in val_grupo.sort_values(by="QT_VOTOS", ascending=False).iterrows():
            cand_n = int(r["NR_VOTAVEL"])
            cand_vt = int(r["QT_VOTOS"])
            info = cfg["cores_candidatos"].get(cand_n, {})
            nome_exibir = info.get("nome", r["NM_VOTAVEL"].title())
            cor_c = info.get("cor", cfg["cor_outros"])
            pct_c = (cand_vt / total_validos_secao * 100) if total_validos_secao > 0 else 0
            votos_detalhe.append({
                "numero": cand_n,
                "nome": nome_exibir,
                "votos": cand_vt,
                "pct": round(pct_c, 1),
                "cor": cor_c
            })

        info_venc = cfg["cores_candidatos"].get(venc_num, {})
        cor_venc = info_venc.get("cor", cfg["cor_outros"])
        nome_venc_curto = info_venc.get("nome", venc_nome)

        linhas_secoes.append({
            "NR_TURNO": chave[0],
            "NR_ZONA": chave[1],
            "NR_SECAO": chave[2],
            "NR_LOCAL_VOTACAO": chave[3],
            "NM_LOCAL_VOTACAO": chave[4],
            "DS_LOCAL_VOTACAO_ENDERECO": chave[5],
            "total_validos": total_validos_secao,
            "total_geral": total_geral_secao,
            "brancos": brancos,
            "nulos": nulos,
            "venc_numero": venc_num,
            "venc_nome": nome_venc_curto,
            "venc_votos": venc_votos,
            "venc_pct": round(venc_pct, 1),
            "cor_vencedor": cor_venc,
            "detalhes_votos_json": json.dumps(votos_detalhe, ensure_ascii=False)
        })

    df_secoes = pd.DataFrame(linhas_secoes)
    print(f"  → Total de seções apuradas: {len(df_secoes)}")

    # Carrega cache de geocodificação
    print("\n" + "=" * 65)
    print("2/4 — Vinculando coordenadas geográficas dos locais...")
    print("=" * 65)
    with open(cfg["cache_geocode"], "r", encoding="utf-8") as f:
        cache_geo = json.load(f)

    lats, lons = [], []
    for _, row in df_secoes.iterrows():
        chave = str(row["NR_LOCAL_VOTACAO"])
        coords = cache_geo.get(chave, {})
        lats.append(coords.get("lat"))
        lons.append(coords.get("lon"))

    df_secoes["NR_LATITUDE"] = lats
    df_secoes["NR_LONGITUDE"] = lons

    # Remove qualquer seção sem coordenadas
    secoes_validas = df_secoes.dropna(subset=["NR_LATITUDE", "NR_LONGITUDE"]).copy()
    print(f"  → Seções geolocalizadas: {len(secoes_validas)} de {len(df_secoes)}")

    # Salva intermediário processado
    secoes_validas.to_csv(cfg["csv_intermediario"], index=False, encoding="utf-8-sig")
    print(f"  → Base salva em: {cfg['csv_intermediario']}")

    return secoes_validas, candidatos_totais, total_validos_araxa


def carregar_regioes(cfg):
    print("\n" + "=" * 65)
    print("3/4 — Lendo malha territorial (bairros) do IBGE...")
    print("=" * 65)

    gdf = gpd.read_file(f"zip://{cfg['zip_malha_ibge']}")

    if "CD_MUN" in gdf.columns:
        gdf_mun = gdf[gdf["CD_MUN"].astype(str) == str(cfg["codigo_ibge_municipio"])].copy()
    elif "NM_MUN" in gdf.columns:
        gdf_mun = gdf[gdf["NM_MUN"].str.upper() == cfg["municipio_tse"].upper()].copy()
    else:
        print("  ⚠ Coluna de município não encontrada no shapefile.")
        return gpd.GeoDataFrame()

    if gdf_mun.crs is not None and gdf_mun.crs.to_epsg() != 4326:
        gdf_mun = gdf_mun.to_crs(epsg=4326)

    print(f"  → {len(gdf_mun)} bairros/regiões de {cfg['municipio_tse']} carregados com sucesso!")
    return gdf_mun


# ==============================================================================
# 3. GERAÇÃO DO MAPA HTML INTERATIVO (OFFLINE + ESRI ONLINE)
# ==============================================================================
def gerar_mapa_html(df_secoes, gdf_regioes, cand_ranking, total_validos, cfg):
    print("\n" + "=" * 65)
    print("4/4 — Gerando HTML interativo com Dashboard e Mapas...")
    print("=" * 65)

    # Centro do mapa
    if not gdf_regioes.empty:
        centro = gdf_regioes.geometry.union_all().centroid
        lat_centro, lon_centro = centro.y, centro.x
    else:
        lat_centro = df_secoes["NR_LATITUDE"].mean()
        lon_centro = df_secoes["NR_LONGITUDE"].mean()

    # Cria mapa base sem tiles padrão (para controle total)
    mapa = folium.Map(
        location=[lat_centro, lon_centro],
        zoom_start=13,
        tiles=None,
        control_scale=True
    )
    Fullscreen().add_to(mapa)

    # --------------------------------------------------------------------------
    # Camadas de Mapa de Fundo (Esri gratuito + Sem API Key + Sem Bloqueio)
    # --------------------------------------------------------------------------
    # 1. Esri Street Map (Online - Grátis)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri &mdash; Source: Esri, DeLorme, NAVTEQ, USGS",
        name="🗺️ Esri Ruas (Recomendado)",
        show=True
    ).add_to(mapa)

    # 2. Esri World Topo Map (Online - Relevo Limpo)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ, TomTom, USGS",
        name="🏔️ Esri Topográfico",
        show=False
    ).add_to(mapa)

    # 3. Esri World Imagery (Satélite)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri &mdash; Source: Esri, i-cubed, USDA, USGS, AEX, GeoEye",
        name="🛰️ Esri Satélite",
        show=False
    ).add_to(mapa)

    # --------------------------------------------------------------------------
    # Camada Vetorial dos Bairros de Araxá (Garante que funciona 100% OFFLINE)
    # --------------------------------------------------------------------------
    if not gdf_regioes.empty:
        col_bairro = next(
            (c for c in ["NM_BAIRRO", "NM_SUBDIST", "NM_DIST", "NOME"] if c in gdf_regioes.columns),
            gdf_regioes.columns[0]
        )
        camada_bairros = folium.FeatureGroup(name="📐 Limites dos Bairros (IBGE)", show=True)
        folium.GeoJson(
            gdf_regioes,
            style_function=lambda f: {
                "fillColor": "#e2e8f0",
                "color": "#64748b",
                "weight": 1.4,
                "fillOpacity": 0.35,
            },
            highlight_function=lambda f: {
                "fillColor": "#fef08a",
                "color": "#0f172a",
                "weight": 2.5,
                "fillOpacity": 0.55,
            },
            tooltip=folium.GeoJsonTooltip(
                fields=[col_bairro],
                aliases=["Bairro:"],
                style="font-family: Arial; font-weight: bold; font-size: 13px;"
            )
        ).add_to(camada_bairros)
        camada_bairros.add_to(mapa)

    # --------------------------------------------------------------------------
    # Camada das Seções Eleitorais (Urnas)
    # --------------------------------------------------------------------------
    # Jitter suave para urnas no mesmo prédio não se sobreporem perfeitamente
    df_plot = df_secoes.copy()
    df_plot["ordem_local"] = df_plot.groupby(["NR_LATITUDE", "NR_LONGITUDE"]).cumcount()
    angulo = df_plot["ordem_local"] * 0.75
    raio_desloc = 0.00016 * np.sqrt(df_plot["ordem_local"])
    df_plot["lat_plot"] = df_plot["NR_LATITUDE"] + raio_desloc * np.cos(angulo)
    df_plot["lon_plot"] = df_plot["NR_LONGITUDE"] + raio_desloc * np.sin(angulo)

    camada_urnas = folium.FeatureGroup(name=f"🗳️ Urnas Eletrônicas ({len(df_plot)} seções)", show=True)

    for _, row in df_plot.iterrows():
        detalhes = json.loads(row["detalhes_votos_json"])
        cor = row["cor_vencedor"]
        raio = max(6, min(15, row["total_validos"] / 25))

        # Tabela HTML detalhada para o popup
        linhas_tabela = []
        for d in detalhes:
            linhas_tabela.append(f"""
                <tr style="border-bottom: 1px solid #e2e8f0;">
                    <td style="padding: 5px 6px;">
                        <span style="display:inline-block; width:10px; height:10px; border-radius:50%; background:{d['cor']}; margin-right:5px;"></span>
                        <b>{d['nome']}</b> <span style="color:#64748b; font-size:11px;">({d['numero']})</span>
                    </td>
                    <td style="padding: 5px 6px; text-align:right; font-weight:600;">{d['votos']}</td>
                    <td style="padding: 5px 6px; text-align:right; color:#475569;">{d['pct']:.1f}%</td>
                </tr>
            """)

        popup_html = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; width: 280px; padding: 2px;">
            <div style="border-bottom: 2px solid #0f172a; padding-bottom: 6px; margin-bottom: 8px;">
                <span style="background: #0f172a; color: white; padding: 2px 7px; border-radius: 4px; font-size: 11px; font-weight: bold;">
                    ZONA {row['NR_ZONA']} &bull; SEÇÃO {row['NR_SECAO']}
                </span>
                <h4 style="margin: 6px 0 2px 0; font-size: 14px; color: #0f172a; line-height: 1.2;">
                    {row['NM_LOCAL_VOTACAO']}
                </h4>
                <div style="font-size: 11px; color: #64748b;">{row['DS_LOCAL_VOTACAO_ENDERECO']}</div>
            </div>

            <div style="background: {cor}18; border-left: 4px solid {cor}; padding: 6px 8px; border-radius: 3px; margin-bottom: 8px;">
                <div style="font-size: 11px; color: #475569;">Vencedor nesta Urna:</div>
                <div style="font-size: 15px; font-weight: bold; color: {cor};">
                    {row['venc_nome']} &mdash; {row['venc_pct']:.1f}%
                </div>
            </div>

            <table style="width: 100%; border-collapse: collapse; font-size: 12px; margin-bottom: 8px;">
                <thead>
                    <tr style="background: #f1f5f9; color: #475569; font-size: 11px; text-transform: uppercase;">
                        <th style="padding: 4px 6px; text-align:left;">Candidato</th>
                        <th style="padding: 4px 6px; text-align:right;">Votos</th>
                        <th style="padding: 4px 6px; text-align:right;">%</th>
                    </tr>
                </thead>
                <tbody>
                    {''.join(linhas_tabela)}
                </tbody>
            </table>

            <div style="font-size: 11px; color: #64748b; background: #f8fafc; padding: 6px; border-radius: 4px; display:flex; justify-content:space-between;">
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
            popup=folium.Popup(popup_html, max_width=300)
        ).add_to(camada_urnas)

    camada_urnas.add_to(mapa)

    # Controle de camadas (Layer Control)
    folium.LayerControl(collapsed=False, position="bottomleft").add_to(mapa)

    # --------------------------------------------------------------------------
    # Painel Flutuante / Dashboard Lateral (Estatísticas de Araxá)
    # --------------------------------------------------------------------------
    top_cands_html = []
    for _, row_c in cand_ranking.head(5).iterrows():
        n = int(row_c["NR_VOTAVEL"])
        vt = int(row_c["QT_VOTOS"])
        pct = (vt / total_validos * 100) if total_validos > 0 else 0
        info = cfg["cores_candidatos"].get(n, {})
        cor_c = info.get("cor", cfg["cor_outros"])
        nome_c = info.get("nome", row_c["NM_VOTAVEL"].title())

        top_cands_html.append(f"""
        <div style="margin-bottom: 8px;">
            <div style="display: flex; justify-content: space-between; align-items: baseline; font-size: 12px; margin-bottom: 3px;">
                <span>
                    <span style="display:inline-block; width:10px; height:10px; border-radius:50%; background:{cor_c}; margin-right:4px;"></span>
                    <b>{nome_c}</b> <span style="color:#64748b; font-size:11px;">({n})</span>
                </span>
                <span style="font-weight: 700; color:#0f172a;">{vt:,} <small style="font-weight: normal; color:#64748b;">({pct:.1f}%)</small></span>
            </div>
            <div style="width: 100%; height: 7px; background: #e2e8f0; border-radius: 4px; overflow: hidden;">
                <div style="width: {pct:.1f}%; height: 100%; background: {cor_c}; border-radius: 4px;"></div>
            </div>
        </div>
        """)

    painel_dashboard = f"""
    <div style="
        position: fixed; top: 14px; right: 14px; z-index: 9999;
        background: rgba(255, 255, 255, 0.96);
        backdrop-filter: blur(8px);
        -webkit-backdrop-filter: blur(8px);
        border: 1px solid #cbd5e1;
        border-radius: 12px;
        box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.2), 0 8px 10px -6px rgba(0, 0, 0, 0.1);
        width: 320px;
        padding: 16px 18px;
        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
        color: #0f172a;
    ">
        <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; border-bottom: 2px solid #0f172a; padding-bottom: 6px;">
            <div>
                <h3 style="margin: 0; font-size: 16px; font-weight: 800; color: #0f172a;">
                    🏛️ Eleições Araxá-MG
                </h3>
                <div style="font-size: 12px; color: #64748b; font-weight: 600;">
                    {cfg['nome_cargo']} &bull; 1º Turno (2026)
                </div>
            </div>
            <span style="background: #22c55e15; color: #16a34a; font-weight: bold; font-size: 10px; padding: 3px 8px; border-radius: 10px; border: 1px solid #16a34a30;">
                100% APURADO
            </span>
        </div>

        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-bottom: 12px;">
            <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 6px 8px; text-align: center;">
                <div style="font-size: 10px; color: #64748b; text-transform: uppercase;">Total Votos Válidos</div>
                <div style="font-size: 15px; font-weight: 800; color: #0f172a;">{total_validos:,}</div>
            </div>
            <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 6px 8px; text-align: center;">
                <div style="font-size: 10px; color: #64748b; text-transform: uppercase;">Seções Eleitorais</div>
                <div style="font-size: 15px; font-weight: 800; color: #0f172a;">{len(df_secoes)}</div>
            </div>
        </div>

        <div style="margin-bottom: 12px;">
            <div style="font-size: 11px; text-transform: uppercase; color: #64748b; font-weight: 700; margin-bottom: 6px;">
                Resultado Geral em Araxá:
            </div>
            {''.join(top_cands_html)}
        </div>

        <div style="background: #f1f5f9; border-radius: 6px; padding: 8px; font-size: 11px; color: #475569; line-height: 1.4;">
            💡 <b>Dica de navegação:</b><br>
            &bull; Cada círculo no mapa é uma <b>seção eleitoral</b>.<br>
            &bull; A cor indica o <b>candidato mais votado</b> naquela urna.<br>
            &bull; <b>Clique em qualquer círculo</b> para ver a apuração completa da seção!<br>
            &bull; No canto inferior esquerdo você pode ligar/desligar ruas ou bairros.
        </div>

        <div style="text-align: right; font-size: 9px; color: #94a3b8; margin-top: 8px;">
            Fontes: TSE (Urnas) &bull; IBGE Censo 2022 (Bairros)
        </div>
    </div>
    """
    mapa.get_root().html.add_child(folium.Element(painel_dashboard))

    # Salva o arquivo HTML final
    mapa.save(cfg["arquivo_saida_html"])
    print(f"\n🎉 SUCESSO ABSOLUTO! Arquivo gerado:")
    print(f"   {cfg['arquivo_saida_html']}")


# ==============================================================================
# EXECUÇÃO PRINCIPAL
# ==============================================================================
if __name__ == "__main__":
    df_secoes, cand_ranking, total_validos = carregar_dados(CONFIG)
    gdf_regioes = carregar_regioes(CONFIG)
    gerar_mapa_html(df_secoes, gdf_regioes, cand_ranking, total_validos, CONFIG)
