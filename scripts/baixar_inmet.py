"""Download dos dados horários das estações automáticas do INMET.

Baixa os arquivos anuais de https://portal.inmet.gov.br/dadoshistoricos, guarda os zips em
<pasta>/inmet_zip (ao rodar de novo, os já baixados são pulados) e junta, numa tabela horária,
as estações a até ``--raio`` km da estação alvo.

Saída:
  <pasta>/inmet_horario.csv   datetime (UTC) e uma coluna <codigo>_<variavel> por estação
  <pasta>/inmet_estacoes.csv  código, nome, coordenadas, altitude, distância ao alvo e período

Uso:
  python scripts/baixar_inmet.py --anos 2006 2026 --alvo A701 --raio 60 --pasta data
"""

import argparse
import io
import math
import re
import time
import unicodedata
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import requests

URL = "https://portal.inmet.gov.br/uploads/dadoshistoricos/{ano}.zip"

# trecho do nome da coluna (sem acento, maiúsculo) -> nome curto; os mais específicos primeiro
VARIAVEIS = [
    ("PRECIPITACAO TOTAL", "chuva"),
    ("PRESSAO ATMOSFERICA MAX", "pressao_max"),
    ("PRESSAO ATMOSFERICA MIN", "pressao_min"),
    ("PRESSAO ATMOSFERICA AO NIVEL DA ESTACAO", "pressao"),
    ("RADIACAO GLOBAL", "radiacao"),
    ("TEMPERATURA DO AR - BULBO SECO", "temp"),
    ("TEMPERATURA DO PONTO DE ORVALHO", "orvalho"),
    ("TEMPERATURA MAXIMA NA HORA", "temp_max"),
    ("TEMPERATURA MINIMA NA HORA", "temp_min"),
    ("TEMPERATURA ORVALHO MAX", "orvalho_max"),
    ("TEMPERATURA ORVALHO MIN", "orvalho_min"),
    ("UMIDADE REL. MAX", "ur_max"),
    ("UMIDADE REL. MIN", "ur_min"),
    ("UMIDADE RELATIVA DO AR", "ur"),
    ("VENTO, DIRECAO", "vento_dir"),
    ("VENTO, RAJADA", "rajada"),
    ("VENTO, VELOCIDADE", "vento_vel"),
]


def _sem_acento(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().upper().strip()


def _num(s: str) -> float:
    """Número em formato brasileiro; ``nan`` se o campo estiver vazio ou com texto."""
    achado = re.search(r"-?\d+(?:[.,]\d+)?", s)
    return float(achado.group().replace(",", ".")) if achado else float("nan")


def baixar(ano: int, pasta: Path, tentativas: int = 10) -> Path:
    """Baixa o zip do ano, continuando de onde parou se a conexão cair."""
    destino = pasta / f"{ano}.zip"
    if destino.exists() and zipfile.is_zipfile(destino):
        return destino
    parcial = destino.with_suffix(".parcial")
    for tentativa in range(1, tentativas + 1):
        inicio = parcial.stat().st_size if parcial.exists() else 0
        cabecalho = {"Range": f"bytes={inicio}-"} if inicio else {}
        try:
            with requests.get(URL.format(ano=ano), headers=cabecalho, stream=True, timeout=120) as r:
                if r.status_code == 416:  # já estava completo
                    break
                r.raise_for_status()
                modo = "ab" if r.status_code == 206 else "wb"  # 200: servidor ignorou o Range, recomeça
                with open(parcial, modo) as f:
                    for bloco in r.iter_content(1 << 20):
                        f.write(bloco)
            if zipfile.is_zipfile(parcial):
                break
        except requests.RequestException as erro:
            print(f"  {ano}: conexão caiu com {parcial.stat().st_size / 1e6:.0f} MB "
                  f"({tentativa}/{tentativas}): {type(erro).__name__}")
            time.sleep(min(5 * tentativa, 30))
    if not (parcial.exists() and zipfile.is_zipfile(parcial)):
        raise RuntimeError(f"não foi possível baixar {ano}; rode de novo para continuar")
    parcial.rename(destino)
    return destino


def metadados(texto: str) -> dict:
    """As 8 primeiras linhas do CSV: região, UF, nome, código, latitude, longitude, altitude, fundação."""
    m = {}
    for linha in texto.splitlines()[:8]:
        chave, _, valor = linha.partition(":")
        m[_sem_acento(chave)] = valor.strip().strip(";").strip()
    return {
        "uf": m.get("UF", ""),
        "nome": m.get("ESTACAO", ""),
        "codigo": m.get("CODIGO (WMO)", ""),
        "lat": _num(m.get("LATITUDE", "")),
        "lon": _num(m.get("LONGITUDE", "")),
        "alt": _num(m.get("ALTITUDE", "")),
    }


def ler_csv(texto: str) -> pd.DataFrame:
    """Dados horários de um CSV do INMET, com índice em UTC e -9999 como ausente."""
    df = pd.read_csv(io.StringIO(texto), sep=";", decimal=",", skiprows=8, dtype=str)
    df.columns = [_sem_acento(c) for c in df.columns]
    col_data = next(c for c in df.columns if c.startswith("DATA"))
    col_hora = next(c for c in df.columns if c.startswith("HORA"))
    data = pd.to_datetime(df[col_data].str.replace("/", "-"), format="%Y-%m-%d")
    hora = pd.to_numeric(df[col_hora].str.extract(r"(\d{2})")[0])
    saida = pd.DataFrame(index=pd.DatetimeIndex(data + pd.to_timedelta(hora, unit="h"), name="datetime"))
    for trecho, nome in VARIAVEIS:
        col = next((c for c in df.columns if c.startswith(trecho)), None)
        if col is not None and nome not in saida:
            v = pd.to_numeric(df[col].str.replace(",", "."), errors="coerce").to_numpy()
            saida[nome] = np.where(v <= -9999, np.nan, v)
    return saida[~saida.index.duplicated()]


def distancia_km(lat1, lon1, lat2, lon2) -> float:
    if any(math.isnan(x) for x in (lat1, lon1, lat2, lon2)):
        return float("inf")
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    c = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)
    return 6371.0 * math.acos(max(-1.0, min(1.0, c)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--anos", type=int, nargs=2, default=[2006, 2026], metavar=("INICIO", "FIM"))
    ap.add_argument("--alvo", default="A701", help="código da estação alvo")
    ap.add_argument("--raio", type=float, default=60.0, help="raio em km em volta do alvo")
    ap.add_argument("--uf", default="SP")
    ap.add_argument("--pasta", default="data")
    args = ap.parse_args()

    pasta = Path(args.pasta)
    pasta_zip = pasta / "inmet_zip"
    pasta_zip.mkdir(parents=True, exist_ok=True)

    # 1. download e leitura dos metadados de todas as estações da UF
    arquivos = []  # (zip, membro, metadados)
    for ano in range(args.anos[0], args.anos[1] + 1):
        print(f"{ano}: baixando")
        z = baixar(ano, pasta_zip)
        with zipfile.ZipFile(z) as zf:
            for membro in zf.namelist():
                if not membro.upper().endswith(".CSV"):
                    continue
                with zf.open(membro) as f:
                    cabecalho = f.read(2000).decode("latin-1")
                m = metadados(cabecalho)
                if m["uf"].upper() == args.uf.upper():
                    arquivos.append((z, membro, m))

    # 2. estações dentro do raio
    alvo = next((m for _, _, m in arquivos if m["codigo"] == args.alvo), None)
    if alvo is None:
        raise SystemExit(f"estação {args.alvo} não encontrada em {args.uf}")
    for _, _, m in arquivos:
        m["distancia_km"] = distancia_km(alvo["lat"], alvo["lon"], m["lat"], m["lon"])
    escolhidos = [a for a in arquivos if a[2]["distancia_km"] <= args.raio]

    # 3. leitura e junção
    partes: dict[str, list[pd.DataFrame]] = {}
    info: dict[str, dict] = {}
    for z, membro, m in escolhidos:
        with zipfile.ZipFile(z) as zf:
            texto = zf.read(membro).decode("latin-1")
        partes.setdefault(m["codigo"], []).append(ler_csv(texto))
        info[m["codigo"]] = m
    tabelas = []
    for codigo, lista in partes.items():
        d = pd.concat(lista).sort_index()
        d = d[~d.index.duplicated(keep="last")]
        info[codigo]["inicio"], info[codigo]["fim"] = d.index.min(), d.index.max()
        tabelas.append(d.add_prefix(f"{codigo}_"))
    dados = pd.concat(tabelas, axis=1).sort_index()
    dados = dados.reindex(pd.date_range(dados.index.min(), dados.index.max(), freq="h", name="datetime"))

    estacoes = pd.DataFrame(info.values()).drop(columns="uf").sort_values("distancia_km")
    estacoes["distancia_km"] = estacoes["distancia_km"].round(1)
    dados.to_csv(pasta / "inmet_horario.csv")
    estacoes.to_csv(pasta / "inmet_estacoes.csv", index=False)
    print(f"\n{len(estacoes)} estações a até {args.raio:g} km de {args.alvo}:")
    print(estacoes[["codigo", "nome", "distancia_km", "inicio", "fim"]].to_string(index=False))
    print(f"\n{pasta / 'inmet_horario.csv'}: {dados.shape[0]} horas, {dados.shape[1]} colunas (horário em UTC)")


if __name__ == "__main__":
    main()
