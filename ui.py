"""Componentes de interface compartilhados."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable

import pandas as pd
import psycopg2
import streamlit as st

MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho",
         "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]


def brl(valor: float | None) -> str:
    s = f"{(valor or 0):,.2f}"
    return "R$ " + s.replace(",", "§").replace(".", ",").replace("§", ".")


def segunda_feira(d: date) -> date:
    return d - timedelta(days=d.weekday())


def rotulo_semana(ref: date) -> str:
    fim = ref + timedelta(days=6)
    return f"{ref:%d/%m} a {fim:%d/%m/%Y}"


def rotulo_mes(ref: date) -> str:
    return f"{MESES[ref.month - 1]}/{ref.year}"


# --------------------------------------------------------------------------- mensagens
def flash(msg: str, icone: str = "ℹ️") -> None:
    st.session_state.setdefault("_flash", []).append((msg, icone))


def mostrar_flash() -> None:
    for msg, icone in st.session_state.pop("_flash", []):
        st.toast(msg, icon=icone)


# --------------------------------------------------------------------------- cards
def cards(total: float, comprado: float, n_comprados: int, n_itens: int) -> None:
    falta = total - comprado
    pct = (n_comprados / n_itens * 100) if n_itens else 0
    st.markdown(
        f"""
<div class="lc-cards">
  <div class="lc-card lc-destaque">
    <span>🛒 No carrinho</span><strong>{brl(comprado)}</strong>
    <small>{n_comprados} de {n_itens} itens</small>
  </div>
  <div class="lc-card">
    <span>⏳ Falta comprar</span><strong>{brl(falta)}</strong>
    <small>{n_itens - n_comprados} itens</small>
  </div>
  <div class="lc-card">
    <span>📋 Total da lista</span><strong>{brl(total)}</strong>
    <small>previsto</small>
  </div>
</div>
<div class="lc-progress"><div style="width:{pct:.0f}%"></div></div>
""",
        unsafe_allow_html=True,
    )


def cards_df(df: pd.DataFrame) -> None:
    total = float(df["subtotal"].fillna(0).sum()) if not df.empty else 0.0
    comprados = df[df["comprado"]] if not df.empty else df
    cards(total, float(comprados["subtotal"].fillna(0).sum()) if not df.empty else 0.0,
          len(comprados), len(df))


# --------------------------------------------------------------------------- editor
def editor_persistente(nome: str, df: pd.DataFrame, salvar: Callable, **kwargs) -> None:
    """data_editor que grava no banco a cada alteração.

    A gravação ocorre no ``on_change`` (antes do rerun), então os cards já aparecem
    atualizados. Depois de gravar, a chave do widget muda para descartar o estado
    de edição pendente — assim os dados exibidos são sempre os do banco.
    """
    ver_key = f"_ver_{nome}"
    ver = st.session_state.setdefault(ver_key, 0)
    key = f"_ed_{nome}_{ver}"

    def _salvar() -> None:
        estado = st.session_state.get(key, {})
        try:
            msgs = salvar(df, estado.get("edited_rows", {}), estado.get("added_rows", []),
                          estado.get("deleted_rows", [])) or []
            for m in msgs:
                flash(m)
        except psycopg2.IntegrityError:
            flash("Já existe um registro com esse nome.", "⚠️")
        except ValueError as e:
            flash(str(e), "⚠️")
        except Exception as e:  # noqa: BLE001 - mostra qualquer falha ao usuário
            flash(f"Erro ao salvar: {e}", "❌")
        st.session_state[ver_key] = ver + 1

    st.data_editor(df, key=key, on_change=_salvar, hide_index=True, width="stretch", **kwargs)
