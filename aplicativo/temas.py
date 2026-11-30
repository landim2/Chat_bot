"""
temas.py - Cores do app (Perfil e aparência) com garantia de leitura.

Cada tema define fundo, menu lateral, caixas (mensagens, campos, botões comuns, avisos), texto,
texto suave (legendas), destaque (botões principais e links) e borda. O contraste segue a WCAG
(padrão de acessibilidade): texto normal precisa de pelo menos 4,5:1 com o fundo em que aparece.
O teste automático (testes/test_sistema.py) confere todas as combinações de todos os temas.
"""

TEMAS = {
    "Claro": {"fundo": "#ffffff", "lateral": "#f3f4f7", "caixa": "#ffffff", "texto": "#262730", "suave": "#565a6a",
              "destaque": "#c2185b", "borda": "#dcdde3"},
    "Rosa": {"fundo": "#fff6f9", "lateral": "#fde6ef", "caixa": "#ffffff", "texto": "#3b2430", "suave": "#6b4a58",
             "destaque": "#b8235a", "borda": "#e8b9cb"},
    "Lilás": {"fundo": "#f9f6ff", "lateral": "#ede5fb", "caixa": "#ffffff", "texto": "#2f2540", "suave": "#5c5070",
              "destaque": "#6a3fc8", "borda": "#d3c4f2"},
    "Verde": {"fundo": "#f5fbf7", "lateral": "#e2f3e8", "caixa": "#ffffff", "texto": "#22352a", "suave": "#4a5f52",
              "destaque": "#1d7347", "borda": "#b9dcc6"},
    "Escuro": {"fundo": "#16181d", "lateral": "#1f2229", "caixa": "#262a33", "texto": "#ececf1", "suave": "#b9bac6",
               "destaque": "#f48fb1", "borda": "#3d4250"},
}

MINIMO = 4.5      # WCAG AA para texto normal


def luminancia(cor):
    h = cor.lstrip("#")
    canais = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canais]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contraste(a, b):
    """Razão de contraste WCAG entre duas cores (1 a 21)."""
    la, lb = sorted([luminancia(a), luminancia(b)], reverse=True)
    return (la + 0.05) / (lb + 0.05)


def letra_sobre(fundo):
    """A cor de letra (branca ou quase preta) que dá mais contraste sobre `fundo` (ex.: botão colorido)."""
    return "#ffffff" if contraste("#ffffff", fundo) >= contraste("#111111", fundo) else "#111111"


def combinacoes(c):
    """Todas as combinações de texto × fundo que aparecem na tela (para o teste de contraste)."""
    letra = letra_sobre(c["destaque"])
    return {
        "texto × fundo": (c["texto"], c["fundo"]),
        "texto × menu lateral": (c["texto"], c["lateral"]),
        "texto × caixas": (c["texto"], c["caixa"]),
        "legenda × fundo": (c["suave"], c["fundo"]),
        "legenda × menu lateral": (c["suave"], c["lateral"]),
        "legenda × caixas": (c["suave"], c["caixa"]),
        "letra do botão × botão": (letra, c["destaque"]),
        "link × fundo": (c["destaque"], c["fundo"]),
        "link × caixas": (c["destaque"], c["caixa"]),
    }


def css(nome):
    """O CSS do tema (vazio para o Claro). Todo elemento que tem fundo próprio recebe fundo E cor de letra
    do tema, para nunca ficar letra clara em fundo claro (ou escura em fundo escuro)."""
    c = TEMAS.get(nome)
    if not c:
        return ""
    letra = letra_sobre(c["destaque"])
    return f"""<style>
      /* fundos */
      [data-testid="stAppViewContainer"], [data-testid="stHeader"], [data-testid="stBottom"] > div,
      [data-testid="stBottomBlockContainer"] {{ background-color: {c['fundo']} !important; }}
      [data-testid="stSidebar"] > div:first-child {{ background-color: {c['lateral']} !important; }}
      /* texto */
      [data-testid="stAppViewContainer"] *, [data-testid="stSidebar"] * {{ color: {c['texto']}; }}
      [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] *, small,
      [data-testid="stWidgetLabel"] small, [data-testid="stMetricDelta"] svg {{ color: {c['suave']} !important; }}
      /* o Streamlit deixa legendas transparentes (60%): a cor "suave" já tem contraste, então sem transparência */
      [data-testid="stCaptionContainer"], [data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] * {{
          opacity: 1 !important; }}
      /* caixas: mensagens, campos, listas de opção, avisos, abas, caixas recolhíveis, formulários */
      [data-testid="stChatMessage"], [data-testid="stExpander"] details, [data-testid="stForm"],
      [data-testid="stAlert"], [data-testid="stAlertContainer"], [data-testid="stVerticalBlockBorderWrapper"] {{
          background-color: {c['caixa']} !important; border-color: {c['borda']} !important; }}
      [data-testid="stAlert"] *, [data-testid="stAlertContainer"] * {{ color: {c['texto']} !important; }}
      /* título das caixas recolhíveis (ex.: "⭐ Maquininha (padrão)"): fundo e letra do tema em TODOS os estados,
         para não herdar um fundo escuro do Streamlit com a letra escura do tema */
      [data-testid="stExpander"] summary, [data-testid="stExpander"] summary:focus,
      [data-testid="stExpander"] summary:focus-visible, [data-testid="stExpander"] summary:active {{
          background-color: {c['caixa']} !important; color: {c['texto']} !important; }}
      [data-testid="stExpander"] summary:hover {{ background-color: {c['lateral']} !important; }}
      [data-testid="stExpander"] summary *, [data-testid="stExpander"] summary svg {{
          color: {c['texto']} !important; fill: {c['texto']} !important; }}
      [data-testid="stExpanderDetails"] {{ background-color: {c['caixa']} !important; }}
      /* cabeçalho das caixas recolhíveis (ex.: "⭐ Maquininha (padrão)"): com e sem o mouse em cima */
      [data-testid="stExpander"] summary, [data-testid="stExpander"] summary:hover,
      [data-testid="stExpander"] summary:focus, [data-testid="stExpander"] details[open] > summary {{
          background-color: {c['caixa']} !important; color: {c['texto']} !important; }}
      [data-testid="stExpander"] summary *, [data-testid="stExpander"] summary:hover * {{
          color: {c['texto']} !important; fill: {c['texto']} !important; }}
      [data-testid="stAlertContainer"] {{ border-left: 4px solid {c['destaque']} !important; }}
      [data-baseweb="select"] div, [data-testid="stSelectbox"] div {{ background-color: transparent !important; }}
      [data-testid="stSelectbox"] div:has(> input), [data-testid="stSelectbox"] input {{
          background-color: {c['caixa']} !important; color: {c['texto']} !important; border-color: {c['borda']} !important; }}
      input, textarea, [data-baseweb="select"] > div, [data-baseweb="input"] > div, [data-baseweb="textarea"],
      [data-testid="stChatInput"] > div, [data-testid="stChatInput"] textarea, [data-testid="stNumberInput"] button,
      [data-testid="stDateInput"] > div > div {{
          background-color: {c['caixa']} !important; color: {c['texto']} !important; border-color: {c['borda']} !important; }}
      input::placeholder, textarea::placeholder {{ color: {c['suave']} !important; opacity: 1 !important; }}
      [data-baseweb="popover"] ul, [data-baseweb="popover"] li, [data-baseweb="menu"], [role="listbox"],
      [role="option"] {{ background-color: {c['caixa']} !important; color: {c['texto']} !important; }}
      [role="option"]:hover, [aria-selected="true"][role="option"] {{ background-color: {c['lateral']} !important; }}
      [data-baseweb="tab-list"] button {{ background-color: transparent !important; }}
      /* marcas de seleção: aba escolhida, botão de opção marcado, chave ligada */
      [data-baseweb="tab-highlight"], [data-testid="stTab"] .react-aria-SelectionIndicator {{
          background-color: {c['destaque']} !important; }}
      /* opção marcada: só a bolinha (label > div > 1º div); o texto (2º div) não muda */
      [data-testid="stRadioOption"][data-selected="true"] > div > div:first-child {{
          background-color: {c['destaque']} !important; border-color: {c['destaque']} !important; }}
      /* chave ligada / caixa marcada: só a chave (o 1º div); o texto ao lado não muda */
      [data-testid="stCheckbox"] [data-selected="true"] > div:first-of-type:not(:has(p)),
      label[data-baseweb="checkbox"] input:checked + div {{
          background-color: {c['destaque']} !important; border-color: {c['destaque']} !important; }}
      [data-testid="stCheckbox"] [data-selected="true"] div:has(> p), [data-testid="stCheckbox"] [data-selected="true"] p {{
          background-color: transparent !important; }}
      [data-testid="stFileUploaderDropzone"] {{ background-color: {c['caixa']} !important; border-color: {c['borda']} !important; }}
      /* botões comuns: fundo das caixas e letra do tema */
      button[kind="secondary"], [data-testid="stBaseButton-secondary"], [data-testid="stBaseButton-secondaryFormSubmit"],
      [data-testid="stDownloadButton"] button, [data-testid="stFileUploaderDropzone"] button {{
          background-color: {c['caixa']} !important; color: {c['texto']} !important; border-color: {c['destaque']} !important; }}
      button[kind="secondary"] *, [data-testid="stBaseButton-secondary"] *, [data-testid="stBaseButton-secondaryFormSubmit"] *,
      [data-testid="stDownloadButton"] button * {{ color: {c['texto']} !important; }}
      /* botões principais: cor de destaque e a letra que mais contrasta com ela */
      button[kind="primary"], [data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {{
          background-color: {c['destaque']} !important; border-color: {c['destaque']} !important; color: {letra} !important; }}
      button[kind="primary"] *, [data-testid="stBaseButton-primary"] *, [data-testid="stBaseButton-primaryFormSubmit"] * {{
          color: {letra} !important; }}
      a, a * {{ color: {c['destaque']} !important; }}
      /* barrinha que aparece ao passar o mouse na tabela/gráfico (baixar, lupa, tela cheia) */
      [data-testid="stElementToolbar"], [data-testid="stElementToolbar"] > div {{
          background-color: {c['caixa']} !important; border: 1px solid {c['borda']} !important; border-radius: 6px; }}
      [data-testid="stElementToolbarButton"], [data-testid="stElementToolbarButton"] button {{
          background-color: {c['caixa']} !important; color: {c['texto']} !important; }}
      [data-testid="stElementToolbar"] svg {{ color: {c['texto']} !important; fill: {c['texto']} !important; }}
      [data-testid="InputInstructions"] {{ color: {c['suave']} !important; opacity: 1 !important; }}
      /* tabelas: borda do tema (o interior é desenhado pelo Streamlit, com letra escura sobre fundo claro) */
      [data-testid="stDataFrame"], [data-testid="stTable"] {{ border: 1px solid {c['borda']}; border-radius: 6px; }}
    </style>"""
