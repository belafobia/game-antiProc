"""Leitura de extratos e faturas.

Cada leitor (OFX, PDF via Gemini) devolve o MESMO formato (ParsedStatement).
O resto do sistema (regras, duplicatas, conferência, tela de revisão) não
sabe de onde veio o arquivo: trocar de banco ou de formato mexe só aqui.
"""
