import streamlit as st

import db
import ui

CATEGORIAS = ["Móveis", "Eletrônicos", "Eletrodomésticos", "Veículo", "Casa", "Roupas", "Saúde", "Lazer", "Outros"]

st.title("🛍️ Compras avulsas")
st.caption("Compras maiores e esporádicas (sofá, computador, carro…). Não entram no cadastro nem no estoque.")

df = db.listar_avulsas()
ui.cards_df(df)

ocultar = st.toggle("Ocultar itens já comprados", key="_ocultar_avulsas")
vis = df[~df["comprado"]].reset_index(drop=True) if ocultar else df

ui.editor_persistente(
    f"avulsas_{int(ocultar)}",
    vis,
    db.aplicar_edicoes_avulsas,
    num_rows="dynamic",
    column_order=["comprado", "descricao", "categoria", "quantidade", "preco_unitario", "subtotal",
                  "comprado_em", "observacao"],
    column_config={
        "comprado": st.column_config.CheckboxColumn("✅", width="small", default=False),
        "descricao": st.column_config.TextColumn("Descrição", required=True, width="medium"),
        "categoria": st.column_config.SelectboxColumn("Categoria", options=CATEGORIAS),
        "quantidade": st.column_config.NumberColumn("Qtd", min_value=0, step=1, format="%g", default=1, width="small"),
        "preco_unitario": st.column_config.NumberColumn("Preço", min_value=0, step=0.01, format="R$ %.2f"),
        "subtotal": st.column_config.NumberColumn("Subtotal", disabled=True, format="R$ %.2f"),
        "comprado_em": st.column_config.DateColumn("Comprado em", disabled=True, format="DD/MM/YYYY"),
        "observacao": st.column_config.TextColumn("Observação"),
    },
)
st.caption("Adicione itens pela última linha da tabela (➕). Para remover, selecione a linha e use a lixeira.")
