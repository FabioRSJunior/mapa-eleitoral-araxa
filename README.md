# Mapa eleitoral interativo de Araxá (MG), eleições 2026

![Python](https://img.shields.io/badge/Python-pandas_+_geopandas-blue)
![Folium](https://img.shields.io/badge/mapa-Folium_/_Leaflet-77B829)
![Dados](https://img.shields.io/badge/dados-TSE_+_IBGE-0f172a)

Transforma os arquivos brutos do TSE (centenas de MB, uma linha por candidato em cada urna do estado) num **mapa interativo da cidade**, com uma bolinha por seção eleitoral, colorida pelo candidato mais votado. Clicando em qualquer urna, aparece a apuração completa dela.

**Mapas gerados:** [Presidente, 1º turno](docs/index.html) · [Governador de MG, 1º turno](docs/governador.html)

## Problema

O resultado oficial por urna é público, mas chega num formato que quase ninguém consegue usar:
- um CSV de **~250 MB compactado** por estado, com todas as seções de todos os municípios e cargos;
- a localização das urnas vem só como **nome da escola e endereço em texto**, sem coordenadas;
- não existe uma visão de **onde, dentro da cidade**, cada candidato foi mais forte.

## Solução

```
ZIP do TSE (votos por seção)  ─┐
                               ├─► filtra município e cargo ─► vencedor, brancos e nulos por seção
locais de votação geocodificados ┘                                   │
                                                                     ▼
ZIP do IBGE (bairros, Censo 2022) ─► limites dos bairros ─► mapa Folium + painel de resultados
```

1. **Leitura direta do ZIP:** o CSV é lido de dentro do arquivo compactado, só com as colunas necessárias, sem descompactar no disco.
2. **Apuração por seção:** para cada urna, o total de válidos, brancos e nulos, o vencedor e a votação de todos os candidatos.
3. **Geolocalização:** os 28 locais de votação da cidade (escolas e prédios públicos) foram associados às coordenadas a partir do endereço oficial do TSE e ficam em [`dados/locais_votacao_araxa.json`](dados/locais_votacao_araxa.json), servindo como cache.
4. **Mapa:**
   - os limites dos bairros vêm do IBGE e aparecem mesmo sem internet;
   - há três fundos de mapa (ruas, topográfico e satélite);
   - urnas no mesmo prédio são espalhadas em espiral para não ficarem sobrepostas;
   - o painel mostra o resultado geral da cidade, e a página de presidente tem também uma tabela por local de votação.

## Resultados

| | |
|---|---|
| Seções eleitorais mapeadas | **248 de 248 (100%)** |
| Locais de votação geolocalizados | **28** |
| Bairros desenhados (IBGE) | **57** |
| Entrada processada por mapa | ZIP de **~240 a 270 MB** (estado inteiro) |
| Tempo para gerar cada mapa | **~15 s** num notebook |
| Saída | um HTML único (~2 MB) que abre em qualquer navegador |

A cidade é configurável (`municipio_tse` e `codigo_ibge_municipio`), assim como o cargo (`codigo_cargo`), então o mesmo código serve para outros municípios e outras disputas. Nesse caso, é preciso geolocalizar os locais de votação da nova cidade.

## Limitações

- **Coordenadas:** 3 dos 28 locais (um povoado rural e dois endereços sem número exato) têm posição aproximada.
- **Proximidade não é residência:** a urna fica onde o eleitor está inscrito para votar, que geralmente é perto de casa, mas não sempre.
- **Sem análise política:** o projeto só mostra o resultado oficial e não faz interpretação nem previsão.
- **Cores e nomes curtos** dos candidatos ficam configurados no código para cada eleição.

## Como rodar

```bash
pip install -r requirements.txt
python baixar_dados.py          # baixa os arquivos oficiais do TSE e do IBGE (~540 MB) em dados/brutos/
python presidente.py            # gera docs/index.html
python governador.py            # gera docs/governador.html
```

## Fontes

- **TSE:** votação por seção eleitoral, eleições 2026 ([Portal de Dados Abertos](https://dadosabertos.tse.jus.br/)).
- **IBGE:** malha de bairros do Censo Demográfico 2022.
