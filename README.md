# Imputação de chuva horária no Mirante de Santana (INMET A701)

Preenchimento de falhas na série horária de chuva da estação automática do INMET no Mirante de Santana (A701, São Paulo). Seis imputadores são combinados em uma média ponderada, com pesos escolhidos por PSO.

## Pergunta

Quanto as estações vizinhas, as outras variáveis da própria estação e a combinação de modelos reduzem o erro de imputação da chuva horária em relação à interpolação linear, quando a estação inteira para de medir?

## Dados

Dados horários das estações automáticas do INMET, de 2006 a 2026, baixados do [portal de dados históricos](https://portal.inmet.gov.br/dadoshistoricos).

| Estação | Código | Distância da A701 | Uso |
|---|---|---|---|
| São Paulo – Mirante de Santana | A701 | — | alvo |
| Barueri | A755 | 26,2 km | vizinha |
| São Paulo – Interlagos | A771 | 27,5 km | vizinha |
| Bragança Paulista | A744 | 59,7 km | só na análise exploratória |

O estudo de imputação usa o período de 15/03/2018 (início da A771) a 30/11/2026. Treino até 2023 e teste a partir de 2024. Os horários estão em UTC.

Arquivos em `data/`:

- `inmet_horario.csv`: série horária de todas as estações, uma coluna por variável (`<código>_<variável>`);
- `inmet_estacoes.csv`: nome, coordenadas, distância até a A701 e período de cada estação;
- `lacunas_A701.csv`: falhas da A701 em que a estação inteira parou (gerado pelo notebook 01).

## Instalação

```bash
git clone https://github.com/GabrielDSAlves/imputacao-chuva.git
cd imputacao-chuva
pip install -r requirements.txt
```

## Uso

1. Baixar os dados (opcional, o CSV já está no repositório):

   ```bash
   python scripts/baixar_inmet.py --anos 2006 2026 --alvo A701 --raio 60 --pasta data
   ```

2. Análise exploratória: `notebooks/01_eda_chuva.ipynb`. As figuras são salvas em `figures/eda/`.

3. Imputação: `notebooks/02_imputacao_chuva.ipynb`. Roda em cerca de 2h no Kaggle com GPU. No Kaggle, adicione `inmet_horario.csv` em *Add Input*. Com `RAPIDO = True` o notebook roda com poucas tentativas do Optuna, só para teste.

## Método

1. **Controle de qualidade.** Picos de chuva com as vizinhas secas só são removidos se a umidade e a temperatura da própria estação também não mostrarem sinal de chuva.
2. **Lacunas artificiais.** Trechos medidos são apagados com a mesma distribuição de tamanhos das falhas reais em que a estação inteira parou. Na lacuna, todas as variáveis da A701 somem. O gabarito tem 20% das horas do período de teste.
3. **Atributos.** Valores nas bordas da lacuna, média e frequência de chuva por mês e hora, chuva das vizinhas em t−1, t e t+1, chuva acumulada nas vizinhas e umidade das vizinhas. Os grupos de atributos só entram se melhorarem a validação no treino.
4. **Imputadores.** Random Forest, GBM com perda de Poisson, modelo em duas etapas (probabilidade de chover × quanto chove), MLP, LSTM bidirecional e IDW. Hiperparâmetros escolhidos por Optuna com TimeSeriesSplit.
5. **Combinação.** Pesos aprendidos com previsões fora da amostra do treino, um conjunto para lacunas de até 3h e outro para as mais longas, com penalidade em direção à média simples. O PSO resolve o problema e o resultado é conferido com SLSQP. Os hiperparâmetros do PSO são ajustados com Optuna para convergir mais rápido.
6. **Avaliação.** RMSE com IC 95% por bootstrap de lacunas, MAE, viés, razão entre total imputado e real, POD, FAR e CSI. Recortes por tamanho da lacuna, intensidade da chuva, vizinhas medindo e estação do ano. Cinco sorteios do gabarito e avaliação dos totais diários.

## Resultados

RMSE e CSI médios em 5 sorteios do gabarito:

| Método | RMSE (mm/h) | CSI |
|---|---|---|
| Combinação (PSO) | 1,414 | 0,448 |
| LSTM | 1,415 | 0,374 |
| MLP | 1,420 | 0,426 |
| Random Forest | 1,428 | 0,443 |
| Média simples | 1,436 | 0,466 |
| GBM | 1,438 | 0,459 |
| IDW | 1,681 | 0,417 |
| Interpolação linear | 1,742 | 0,373 |

- Os modelos reduzem o erro em cerca de 19% em relação à interpolação linear e 16% em relação ao IDW.
- A combinação tem o menor RMSE médio, mas empata com LSTM e MLP. Os erros dos métodos têm correlação de 0,96 a 0,99, o que limita o ganho de qualquer combinação.
- Nas horas com mais de 5 mm, todos os métodos erram cerca de 12 mm/h e subestimam a chuva. As vizinhas a 26 km não registram a chuva convectiva local.
- O PSO chega ao mesmo ótimo que o SLSQP. Com os hiperparâmetros do Optuna, converge mais rápido que a configuração clássica (Wilcoxon, p = 0,027).

## Estrutura

```
.
├── data/
│   ├── inmet_estacoes.csv
│   ├── inmet_horario.csv
│   └── lacunas_A701.csv
├── figures/
│   └── eda/
├── notebooks/
│   ├── 01_eda_chuva.ipynb
│   └── 02_imputacao_chuva.ipynb
├── scripts/
│   └── baixar_inmet.py
├── requirements.txt
└── README.md
```

## Fonte dos dados

Instituto Nacional de Meteorologia (INMET). Banco de dados históricos das estações automáticas. Disponível em https://portal.inmet.gov.br/dadoshistoricos.