import pandas as pd
import streamlit as st

import db
import ui

st.title("🏠 Estoque")
st.caption("Entra automaticamente quando você marca ✅ um item nas listas. "
           "Dê baixa no consumo aqui ou corrija o valor direto na tabela.")

df = db.listar_produtos(somente_ativos=True)

with st.form("_baixa", clear_on_submit=True):
    st.markdown("**Dar baixa (consumo)**")
    c1, c2 = st.columns([3, 1])
    pid = c1.selectbox("Produto", df["id"].tolist(), index=None, placeholder="Escolha o produto…",
                       format_func=dict(zip(df["id"], df["nome"] + " (" + df["unidade"] + ")")).get)
    qtd = c2.number_input("Qtd", min_value=0.0, value=1.0, step=1.0)
    if st.form_submit_button("Dar baixa", type="primary", width="stretch") and pid and qtd:
        db.baixar_estoque(int(pid), qtd)
        ui.flash("Baixa registrada.", "✅")
        st.rerun()

filtro = st.segmented_control("Mostrar", ["Com estoque", "Zerados", "Todos"], default="Com estoque")
vis = df
if filtro == "Com estoque":
    vis = df[df["estoque"] > 0]
elif filtro == "Zerados":
    vis = df[df["estoque"] <= 0]
vis = vis.reset_index(drop=True)


def _salvar(base, edited, added, deleted):
    for pos, mud in edited.items():
        if "estoque" in mud:
            db.ajustar_estoque(int(base.iloc[int(pos)]["id"]), float(mud["estoque"] or 0))


ui.editor_persistente(
    f"estoque_{filtro}",
    vis,
    _salvar,
    num_rows="fixed",
    column_order=["nome", "estoque", "unidade"],
    column_config={
        "nome": st.column_config.TextColumn("Produto", disabled=True, width="medium"),
        "estoque": st.column_config.NumberColumn("Estoque", min_value=0, step=0.001, format="%g"),
        "unidade": st.column_config.TextColumn("Un", disabled=True, width="small"),
    },
)

with st.expander("📜 Últimas movimentações"):
    mov = db.movimentos_recentes()
    if mov.empty:
        st.caption("Nenhuma movimentação ainda.")
    else:
        mov["criado_em"] = pd.to_datetime(mov["criado_em"]).dt.tz_convert("America/Sao_Paulo").dt.strftime("%d/%m %H:%M")
        st.dataframe(
            mov, hide_index=True, width="stretch",
            column_config={
                "criado_em": "Quando", "nome": "Produto",
                "quantidade": st.column_config.NumberColumn("Qtd", format="%+g"),
                "unidade": "Un", "motivo": "Motivo",
            },
        )
