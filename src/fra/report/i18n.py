"""All fixed report text, in both languages side by side (ADR-0005).

Keeping it in one place means adding a language is a data change, and the disclaimer
text is identical in every report because code writes it, not the model.
"""

TEXT: dict[str, dict[str, str]] = {
    "en": {
        "question": "Question",
        "summary": "Summary",
        "findings": "Key findings",
        "data": "Data",
        "reported": "Reported figures",
        "calculated": "Calculated indicators",
        "definitions": "Definitions used",
        "metric": "Metric",
        "indicator": "Indicator",
        "period_end": "Period end",
        "sources_row": "Sources",
        "limitations": "Data limitations",
        "no_limitations": "None detected.",
        "validation": "Automatic checks",
        "validation_ok": "All {n} numbers in the narrative matched the source data, and all citations refer to real sources.",
        "validation_warn": "The following problems remained after one correction attempt. Treat the affected statements with caution:",
        "sources": "Sources",
        "facts_used": "Facts used",
        "filed": "filed",
        "accession": "accession",
        "run": "Run details",
        "model": "Model",
        "tokens": "Tokens (input / output)",
        "cost": "Estimated cost at paid list price",
        "cost_unknown": "unknown (model not in the price table)",
        "generated": "Generated",
        "not_available": "n/a",
        "not_meaningful": "n/m",
        "fye_note": "Fiscal years are labelled as the company labels them; see the period-end row for exact dates.",
        "vintage_note": (
            "Values are as most recently reported: when a later filing restates or reclassifies an earlier year, "
            "the later figure is used and that filing is cited, so it may differ from the original filing for that year."
        ),
        "advice_notice": (
            "**This tool does not give investment advice.** It cannot tell you whether to buy, sell or hold "
            "any security. Below is a factual summary of the company's reported financials, which may help you "
            "do your own research or talk to a licensed professional."
        ),
        "no_company": "No company could be identified from the question, so no data was retrieved.",
        "no_data_retrieved": ("A company was identified ({names}), but no financial data was retrieved for it, "
                              "so no report was written. See the data limitations."),
        "clarification_title": "Clarification needed",
        "clarification": "The question needs clarification before any data is retrieved",
        "possible_matches": "Possible matches",
        "incomplete_banner": ("**Incomplete research:** the research step ended early ({reason}). "
                              "The report covers only the data below."),
        "ending_text": "the model stopped calling tools without declaring the research finished",
        "ending_stalled": "several turns in a row produced no usable tool call",
        "ending_max_calls": "the limit of {n} model calls was reached",
        "mode": "Mode",
        "mode_agent": "agent",
        "research_ended": "research ended",
        "model_call": "model call",
        "model_calls": "model calls",
        "disclaimer": (
            "*This report is generated automatically from public filings for informational and educational purposes "
            "only. It is not investment, financial, legal or tax advice, and it is not a recommendation to buy or "
            "sell any security. Figures come from company filings as reported to the SEC and may later be amended or "
            "restated. The analysis may contain errors; verify figures against the cited sources before relying on "
            "them.*"
        ),
    },
    "pt": {
        "question": "Pergunta",
        "summary": "Resumo",
        "findings": "Principais constatações",
        "data": "Dados",
        "reported": "Valores reportados",
        "calculated": "Indicadores calculados",
        "definitions": "Definições utilizadas",
        "metric": "Métrica",
        "indicator": "Indicador",
        "period_end": "Fim do período",
        "sources_row": "Fontes",
        "limitations": "Limitações dos dados",
        "no_limitations": "Nenhuma identificada.",
        "validation": "Verificações automáticas",
        "validation_ok": "Todos os {n} números do texto conferem com os dados de origem, e todas as citações se referem a fontes reais.",
        "validation_warn": "Os problemas abaixo persistiram após uma tentativa de correção. Trate as afirmações afetadas com cautela:",
        "sources": "Fontes",
        "facts_used": "Dados usados",
        "filed": "enviado em",
        "accession": "protocolo",
        "run": "Detalhes da execução",
        "model": "Modelo",
        "tokens": "Tokens (entrada / saída)",
        "cost": "Custo estimado pelo preço de tabela pago",
        "cost_unknown": "desconhecido (modelo fora da tabela de preços)",
        "generated": "Gerado em",
        "not_available": "n/d",
        "not_meaningful": "n/s",
        "fye_note": "Os anos fiscais seguem a nomenclatura da própria empresa; veja a linha de fim do período para as datas exatas.",
        "vintage_note": (
            "Os valores são os mais recentemente reportados: quando um documento posterior reapresenta ou reclassifica um "
            "ano anterior, usa-se o valor posterior e cita-se esse documento, que pode diferir do documento original daquele ano."
        ),
        "advice_notice": (
            "**Esta ferramenta não oferece recomendação de investimento.** Ela não pode dizer se você deve comprar, "
            "vender ou manter qualquer ativo. Abaixo está um resumo factual das demonstrações financeiras reportadas "
            "pela empresa, que pode ajudar na sua própria pesquisa ou na conversa com um profissional habilitado."
        ),
        "no_company": "Nenhuma empresa pôde ser identificada na pergunta; portanto, nenhum dado foi obtido.",
        "no_data_retrieved": ("Uma empresa foi identificada ({names}), mas nenhum dado financeiro foi obtido para "
                              "ela; portanto, nenhum relatório foi escrito. Veja as limitações dos dados."),
        "clarification_title": "Esclarecimento necessário",
        "clarification": "A pergunta precisa de esclarecimento antes que qualquer dado seja obtido",
        "possible_matches": "Possíveis correspondências",
        "incomplete_banner": ("**Pesquisa incompleta:** a etapa de pesquisa terminou antes do previsto ({reason}). "
                              "O relatório cobre apenas os dados abaixo."),
        "ending_text": "o modelo parou de chamar ferramentas sem declarar a pesquisa concluída",
        "ending_stalled": "várias rodadas seguidas não produziram nenhuma chamada de ferramenta utilizável",
        "ending_max_calls": "o limite de {n} chamadas ao modelo foi atingido",
        "mode": "Modo",
        "mode_agent": "agente",
        "research_ended": "pesquisa encerrada",
        "model_call": "chamada ao modelo",
        "model_calls": "chamadas ao modelo",
        "disclaimer": (
            "*Este relatório é gerado automaticamente a partir de documentos públicos, apenas para fins informativos e "
            "educacionais. Não constitui recomendação de investimento, nem aconselhamento financeiro, jurídico ou "
            "tributário, nem sugestão de compra ou venda de qualquer valor mobiliário. Os números vêm dos documentos "
            "enviados pelas empresas à SEC e podem ser posteriormente corrigidos ou reapresentados. A análise pode "
            "conter erros; confira os números nas fontes citadas antes de utilizá-los.*"
        ),
    },
}


def t(lang: str, key: str, **kwargs) -> str:
    text = TEXT[lang][key]
    return text.format(**kwargs) if kwargs else text
