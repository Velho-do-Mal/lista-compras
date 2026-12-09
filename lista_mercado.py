"""Tela das listas de mercado (semanal e mensal)."""
from __future__ import annotations

from datetime import date
from functools import partial

import streamlit as st

import db
import ui


def _seletor_lista(tipo: str, ref_atual: date, rotulo) -> int | None:
    listas = db.listar_listas(tipo)
    nome = "da semana" if tipo == "semanal" else "do mês"

    if not listas.empty:
        opcoes = listas["id"].tolist()
        labels = {
            r.id: f"{rotulo(r.referencia)}  ·  {r.itens} itens  ·  {ui.brl(r.total)}"
            for r in listas.itertuples()
        }
        atual = listas.loc[listas["referencia"] == ref_atual, "id"]
        padrao = st.session_state.get(f"_lista_{tipo}")
        if padrao not in opcoes:
            padrao = int(atual.iloc[0]) if not atual.empty else opcoes[0]
        lista_id = st.selectbox(
            "Lista", opcoes, index=opcoes.index(padrao), format_func=labels.get,
            key=f"_sel_{tipo}", label_visibility="collapsed",
        )
        st.session_state[f"_lista_{tipo}"] = lista_id
    else:
        lista_id = None

    tem_atual = not listas.empty and (listas["referencia"] == ref_atual).any()
    with st.expander(f"➕ Nova lista {nome}", expanded=listas.empty):
        if tipo == "semanal":
            d = st.date_input("Semana (qualquer dia dela)", value=ref_atual, format="DD/MM/YYYY")
            ref = ui.segunda_feira(d)
            st.caption(f"Semana de {ui.rotulo_semana(ref)}")
        else:
            c1, c2 = st.columns(2)
            mes = c1.selectbox("Mês", range(1, 13), index=ref_atual.month - 1,
                               format_func=lambda m: ui.MESES[m - 1])
            ano = c2.number_input("Ano", value=ref_atual.year, min_value=2020, max_value=2100, step=1)
            ref = date(int(ano), int(mes), 1)
        copiar = None
        if not listas.empty:
            copiar = st.selectbox(
                "Copiar produtos de outra lista (opcional)", [None] + listas["id"].tolist(),
                format_func=lambda i: "Não copiar — começar vazia" if i is None
                else rotulo(listas.loc[listas["id"] == i, "referencia"].iloc[0]),
            )
        if st.button("Criar lista", type="primary", width="stretch"):
            novo_id, criada = db.obter_ou_criar_lista(tipo, ref, copiar)
            st.session_state[f"_lista_{tipo}"] = novo_id
            ui.flash("Lista criada!" if criada else "Essa lista já existia — abri ela para você.",
                     "✅" if criada else "ℹ️")
            st.rerun()
    if not tem_atual and not listas.empty:
        st.caption(f"Ainda não há lista {nome} atual.")
    return lista_id


def _adicionar(lista_id: int, produtos) -> None:
    with st.popover("➕ Adicionar produtos", width="stretch"):
        ativos = produtos[produtos["ativo"]]
        with st.form(f"_add_{lista_id}", clear_on_submit=True, border=False):
            ids = st.multiselect(
                "Produtos do cadastro", ativos["id"].tolist(),
                format_func=dict(zip(ativos["id"], ativos["nome"])).get,
                placeholder="Digite para buscar…",
            )
            qtd = st.number_input("Quantidade", min_value=0.0, value=1.0, step=1.0)
            if st.form_submit_button("Adicionar à lista", type="primary", width="stretch") and ids:
                for m in db.adicionar_itens(lista_id, [int(i) for i in ids], qtd):
                    ui.flash(m, "⚠️")
                st.rerun()

        st.markdown("**Produto que ainda não está no cadastro**")
        with st.form(f"_novo_{lista_id}", clear_on_submit=True, border=False):
            nome = st.text_input("Nome")
            c1, c2, c3 = st.columns(3)
            unidade = c1.selectbox("Unidade", db.UNIDADES)
            preco = c2.number_input("Preço unit.", min_value=0.0, step=0.10, format="%.2f")
            qtd2 = c3.number_input("Qtd", min_value=0.0, value=1.0, step=1.0)
            if st.form_submit_button("Cadastrar e adicionar", width="stretch"):
                try:
                    db.adicionar_produto_novo(lista_id, nome, unidade, preco, qtd2)
                    ui.flash(f"'{nome.strip()}' cadastrado e adicionado.", "✅")
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))


def _remover(lista_id: int, itens) -> None:
    with st.popover("🗑️ Remover itens", width="stretch", disabled=itens.empty):
        with st.form(f"_rem_{lista_id}", clear_on_submit=True, border=False):
            rotulos = {
                int(r.id): f"{'✅ ' if r.comprado else ''}{r.produto} — {r.quantidade:g} {r.unidade} · {ui.brl(r.subtotal)}"
                for r in itens.itertuples()
            }
            ids = st.multiselect("Itens a remover", list(rotulos), format_func=rotulos.get,
                                 placeholder="Escolha os itens…")
            st.caption("Remove só desta lista: o produto continua no cadastro. "
                       "Itens já marcados ✅ têm o estoque estornado.")
            if st.form_submit_button("Remover selecionados", type="primary", width="stretch"):
                if not ids:
                    st.warning("Escolha ao menos um item.")
                else:
                    n = db.remover_itens(lista_id, [int(i) for i in ids])
                    ui.flash(f"{n} item(ns) removido(s) da lista.", "🗑️")
                    st.rerun()


def render(tipo: str) -> None:
    hoje = date.today()
    if tipo == "semanal":
        st.title("🗓️ Lista da semana")
        ref_atual, rotulo = ui.segunda_feira(hoje), ui.rotulo_semana
    else:
        st.title("📅 Lista do mês")
        ref_atual, rotulo = date(hoje.year, hoje.month, 1), ui.rotulo_mes

    lista_id = _seletor_lista(tipo, ref_atual, rotulo)
    if lista_id is None:
        st.info("Crie a primeira lista acima para começar.")
        return

    itens = db.itens_da_lista(lista_id)
    produtos = db.listar_produtos()
    ui.cards_df(itens)

    col_add, col_rem = st.columns(2)
    with col_add:
        _adicionar(lista_id, produtos)
    with col_rem:
        _remover(lista_id, itens)

    ocultar = st.toggle("Ocultar itens já comprados", key=f"_ocultar_{tipo}")
    vis = itens[~itens["comprado"]].reset_index(drop=True) if ocultar else itens
    vis = vis.assign(remover=False)

    ui.editor_persistente(
        f"lista_{lista_id}_{int(ocultar)}",
        vis,
        partial(db.aplicar_edicoes_lista, lista_id),
        num_rows="dynamic",
        column_order=["comprado", "produto", "quantidade", "unidade", "preco_unitario", "subtotal", "remover"],
        column_config={
            "comprado": st.column_config.CheckboxColumn("✅", width=36, default=False),
            "produto": st.column_config.SelectboxColumn(
                "Produto", options=produtos["nome"].tolist(), required=True, width=130),
            "quantidade": st.column_config.NumberColumn("Qtd", min_value=0, step=0.001, format="%g", width=48),
            "unidade": st.column_config.TextColumn("Un", disabled=True, width=40),
            "preco_unitario": st.column_config.NumberColumn("Preço", min_value=0, step=0.01, format="%.2f", width=64),
            "subtotal": st.column_config.NumberColumn("Total", disabled=True, format="%.2f", width=70),
            "remover": st.column_config.CheckboxColumn(
                "🗑️", width=36, default=False, help="Marque para remover o item desta lista"),
        },
    )
    st.caption("Marque ✅ ao colocar no carrinho e 🗑️ para tirar o item da lista. O preço alterado aqui vale só para esta lista "
               "(exceto na primeira compra do produto, que atualiza o cadastro). "
               "A lista em si não pode ser apagada.")
