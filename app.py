"""Lista de Compras — Streamlit + Postgres (Neon). Sem login."""
import streamlit as st

import db
import ui

st.set_page_config(page_title="Lista de Compras", page_icon="🛒", layout="centered",
                   initial_sidebar_state="collapsed")

st.markdown(
    """
<style>
.block-container {padding-top: 3.2rem; padding-bottom: 3rem;}
h1 {font-size: 1.6rem !important;}
.lc-cards {display: grid; grid-template-columns: repeat(3, 1fr); gap: .5rem; margin: .25rem 0 .5rem;}
.lc-card {border: 1px solid rgba(128,128,128,.25); border-radius: .75rem; padding: .6rem .7rem;
          display: flex; flex-direction: column; gap: .1rem; background: rgba(128,128,128,.06);}
.lc-card span {font-size: .78rem; opacity: .8;}
.lc-card strong {font-size: 1.15rem; line-height: 1.3; white-space: nowrap;}
.lc-card small {font-size: .72rem; opacity: .65;}
.lc-destaque {background: #16a34a; border-color: #16a34a; color: #fff;}
.lc-destaque span, .lc-destaque small {opacity: .92;}
.lc-progress {height: 6px; border-radius: 3px; background: rgba(128,128,128,.2); margin-bottom: .75rem;}
.lc-progress div {height: 100%; border-radius: 3px; background: #16a34a; transition: width .3s;}
@media (max-width: 640px) {
  .lc-cards {grid-template-columns: 1fr 1fr;}
  .lc-destaque {grid-column: 1 / -1;}
  .lc-destaque strong {font-size: 1.6rem;}
}
</style>
""",
    unsafe_allow_html=True,
)

try:
    db._pool()  # conecta e garante o schema
except Exception as e:  # noqa: BLE001
    st.error(f"Não foi possível conectar ao banco de dados: {e}")
    st.stop()

pg = st.navigation(
    [
        st.Page("views/semana.py", title="Semana", icon="🗓️", default=True),
        st.Page("views/mes.py", title="Mês", icon="📅"),
        st.Page("views/avulsas.py", title="Avulsas", icon="🛍️"),
        st.Page("views/produtos.py", title="Produtos", icon="📦"),
        st.Page("views/estoque.py", title="Estoque", icon="🏠"),
    ],
    position="top",
)
ui.mostrar_flash()
pg.run()
