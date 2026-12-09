import streamlit as st

import db
import ui

st.title("📦 Produtos")
st.caption("Cadastro de referência. O preço aqui é o padrão ao adicionar o produto numa lista; "
           "alterar o preço dentro de uma lista não muda este cadastro.")

df = db.listar_produtos()
busca = st.text_input("Buscar", placeholder="Filtrar por nome…", label_visibility="collapsed")
mostrar_inativos = st.toggle("Mostrar inativos", value=False)

vis = df if mostrar_inativos else df[df["ativo"]]
if busca:
    vis = vis[vis["nome"].str.contains(busca, case=False, na=False, regex=False)]
vis = vis.reset_index(drop=True)

c1, c2 = st.columns(2)
c1.metric("Produtos ativos", int(df["ativo"].sum()), border=True)
c2.metric("Sem preço definido", int((df["ativo"] & df["preco_unitario"].isna()).sum()), border=True)

ui.editor_persistente(
    f"produtos_{int(mostrar_inativos)}_{busca}",
    vis,
    db.aplicar_edicoes_produtos,
    num_rows="dynamic",
    column_order=["nome", "unidade", "preco_unitario", "estoque", "ativo"],
    column_config={
        "nome": st.column_config.TextColumn("Produto", required=True, width="medium"),
        "unidade": st.column_config.SelectboxColumn("Un", options=db.UNIDADES, default="un", width="small"),
        "preco_unitario": st.column_config.NumberColumn("Preço unit.", min_value=0, step=0.01, format="R$ %.2f"),
        "estoque": st.column_config.NumberColumn("Estoque", disabled=True, format="%g", width="small"),
        "ativo": st.column_config.CheckboxColumn("Ativo", default=True, width="small"),
    },
)
st.caption("Adicione pela última linha (➕). Produto já usado em alguma lista não é excluído, apenas inativado.")
