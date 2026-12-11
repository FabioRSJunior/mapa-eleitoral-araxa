"""Baixa os dados públicos oficiais usados pelos mapas (TSE e IBGE) para dados/brutos/.

Uso:
    python baixar_dados.py            # baixa tudo (~540 MB)
    python baixar_dados.py --so-mg    # só governador (MG + bairros, ~300 MB)
"""
import sys
import urllib.request
from pathlib import Path

TSE = "https://cdn.tse.jus.br/estatistica/sead/odsele/votacao_secao"
IBGE = ("https://geoftp.ibge.gov.br/organizacao_do_territorio/malhas_territoriais/"
        "malhas_de_setores_censitarios__divisoes_intramunicipais/censo_2022/bairros/shp/BR")
ARQUIVOS = {
    "votacao_secao_2026_BR.zip": f"{TSE}/votacao_secao_2026_BR.zip",   # Presidente (votos por seção)
    "votacao_secao_2026_MG.zip": f"{TSE}/votacao_secao_2026_MG.zip",   # Governador e demais cargos de MG
    "BR_bairros_CD2022.zip": f"{IBGE}/BR_bairros_CD2022.zip",           # Malha de bairros, Censo 2022
}
DESTINO = Path(__file__).parent / "dados" / "brutos"


def baixar(nome, url):
    alvo = DESTINO / nome
    if alvo.exists():
        print(f"  já existe: {nome}")
        return
    print(f"  baixando {nome} ...")
    urllib.request.urlretrieve(url, alvo)
    print(f"  ok ({alvo.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    DESTINO.mkdir(parents=True, exist_ok=True)
    for nome, url in ARQUIVOS.items():
        if "--so-mg" in sys.argv and nome.endswith("_BR.zip"):
            continue
        baixar(nome, url)
