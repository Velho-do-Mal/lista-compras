"""Camada de dados: conexão com o Postgres (Neon), schema e regras de negócio.

Regras principais
-----------------
* Listas semanais e mensais nunca são apagadas (bloqueado também por trigger no banco);
  só os itens podem ser removidos.
* O preço do item na lista é independente do cadastro. O cadastro só é atualizado
  automaticamente quando o produto ainda não tem preço ou na *primeira compra* do produto.
* Marcar um item como comprado lança a quantidade no estoque; desmarcar, alterar a
  quantidade ou remover o item faz o estorno da diferença (campo ``estoque_lancado``).
"""
from __future__ import annotations

import os
import time
import tomllib
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import pandas as pd
import psycopg2
import psycopg2.extensions
import psycopg2.pool
import streamlit as st
from psycopg2.extras import RealDictCursor

# numeric -> float (evita Decimal nos DataFrames)
_DEC2FLOAT = psycopg2.extensions.new_type(
    psycopg2.extensions.DECIMAL.values,
    "DEC2FLOAT",
    lambda v, c: float(v) if v is not None else None,
)
psycopg2.extensions.register_type(_DEC2FLOAT)

UNIDADES = ["un", "kg", "g", "L", "ml", "pct", "cx", "dz", "bandeja", "fardo", "lata", "garrafa"]

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS produtos (
    id              SERIAL PRIMARY KEY,
    nome            TEXT NOT NULL,
    unidade         TEXT NOT NULL DEFAULT 'un',
    preco_unitario  NUMERIC(12,2),
    estoque         NUMERIC(12,3) NOT NULL DEFAULT 0,
    ativo           BOOLEAN NOT NULL DEFAULT TRUE,
    criado_em       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_produtos_nome ON produtos (lower(nome));

CREATE TABLE IF NOT EXISTS listas (
    id          SERIAL PRIMARY KEY,
    tipo        TEXT NOT NULL CHECK (tipo IN ('semanal', 'mensal')),
    referencia  DATE NOT NULL,
    criado_em   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tipo, referencia)
);

CREATE TABLE IF NOT EXISTS itens_lista (
    id               SERIAL PRIMARY KEY,
    lista_id         INTEGER NOT NULL REFERENCES listas(id),
    produto_id       INTEGER NOT NULL REFERENCES produtos(id),
    quantidade       NUMERIC(12,3) NOT NULL DEFAULT 1,
    preco_unitario   NUMERIC(12,2) NOT NULL DEFAULT 0,
    comprado         BOOLEAN NOT NULL DEFAULT FALSE,
    comprado_em      TIMESTAMPTZ,
    estoque_lancado  NUMERIC(12,3) NOT NULL DEFAULT 0,
    criado_em        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (lista_id, produto_id)
);

CREATE TABLE IF NOT EXISTS compras_avulsas (
    id              SERIAL PRIMARY KEY,
    descricao       TEXT NOT NULL,
    categoria       TEXT,
    quantidade      NUMERIC(12,3) NOT NULL DEFAULT 1,
    preco_unitario  NUMERIC(12,2) NOT NULL DEFAULT 0,
    comprado        BOOLEAN NOT NULL DEFAULT FALSE,
    comprado_em     TIMESTAMPTZ,
    observacao      TEXT,
    criado_em       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS movimentos_estoque (
    id             SERIAL PRIMARY KEY,
    produto_id     INTEGER NOT NULL REFERENCES produtos(id),
    quantidade     NUMERIC(12,3) NOT NULL,
    motivo         TEXT NOT NULL,
    item_lista_id  INTEGER,
    criado_em      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION bloquear_delete_lista() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Listas semanais e mensais não podem ser apagadas.';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE TRIGGER trg_bloquear_delete_lista
    BEFORE DELETE ON listas
    FOR EACH ROW EXECUTE FUNCTION bloquear_delete_lista();
"""


# --------------------------------------------------------------------------- conexão
def _procurar_url(dados) -> str | None:
    """Procura uma URL postgres em qualquer formato comum de secrets:
    [database] url=..., DATABASE_URL=..., [connections.postgresql] url=..., etc."""
    try:
        itens = dict(dados).items()
    except (TypeError, ValueError):
        return None
    preferidas = ("url", "database_url", "db_url", "postgres_url", "neon_url", "uri")
    for chave, valor in sorted(itens, key=lambda kv: str(kv[0]).lower() not in preferidas):
        if isinstance(valor, str) and valor.strip().startswith(("postgresql://", "postgres://")):
            return valor.strip()
        if not isinstance(valor, str):
            if (achou := _procurar_url(valor)):
                return achou
    return None


def _database_url() -> str:
    if url := os.environ.get("DATABASE_URL"):
        return url.strip()
    # 1) st.secrets (Streamlit Cloud ou .streamlit/secrets.toml da pasta de execução)
    try:
        if url := _procurar_url(st.secrets):
            return url
    except Exception:  # noqa: BLE001 - sem arquivo de secrets
        pass
    # 2) secrets.toml ao lado do app (quando o streamlit é iniciado de outra pasta)
    arquivo = Path(__file__).resolve().parent / ".streamlit" / "secrets.toml"
    if arquivo.exists():
        with arquivo.open("rb") as f:
            if url := _procurar_url(tomllib.load(f)):
                return url
    raise RuntimeError(
        "URL do banco não encontrada. No Streamlit Cloud, abra Settings → Secrets e cole:\n\n"
        '[database]\nurl = "postgresql://usuario:senha@host/neondb?sslmode=require"\n\n'
        "Localmente, use o arquivo .streamlit/secrets.toml (mesmo formato) ou a variável DATABASE_URL."
    )


@st.cache_resource(show_spinner=False)
def _pool() -> psycopg2.pool.ThreadedConnectionPool:
    pool = psycopg2.pool.ThreadedConnectionPool(1, 5, _database_url(), connect_timeout=15)
    conn = pool.getconn()
    try:
        with conn, conn.cursor() as cur:
            cur.execute(SCHEMA_SQL)
    finally:
        pool.putconn(conn)
    return pool


_ultimo_uso: dict[int, float] = {}


@contextmanager
def cursor():
    """Cursor em transação (commit no fim, rollback em erro). Reconecta se o Neon
    tiver derrubado a conexão ociosa."""
    pool = _pool()
    conn = pool.getconn()
    try:
        # Só testa a conexão se ficou ociosa (o Neon derruba conexões paradas);
        # evita uma ida ao servidor a cada consulta.
        if conn.closed or time.monotonic() - _ultimo_uso.get(id(conn), 0) > 60:
            try:
                with conn.cursor() as c:
                    c.execute("SELECT 1")
                conn.rollback()
            except (psycopg2.OperationalError, psycopg2.InterfaceError):
                pool.putconn(conn, close=True)
                conn = pool.getconn()
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                yield cur
    finally:
        _ultimo_uso[id(conn)] = time.monotonic()
        if not conn.closed:
            pool.putconn(conn)
        else:
            pool.putconn(conn, close=True)


def _df(rows, colunas: dict[str, str]) -> pd.DataFrame:
    """DataFrame com dtypes fixos (mesmo vazio, para o data_editor saber os tipos)."""
    df = pd.DataFrame(rows, columns=list(colunas))
    return df.astype(colunas) if not df.empty else pd.DataFrame(
        {c: pd.Series(dtype=t) for c, t in colunas.items()}
    )


# --------------------------------------------------------------------------- produtos
def listar_produtos(somente_ativos: bool = False) -> pd.DataFrame:
    with cursor() as cur:
        cur.execute(
            "SELECT id, nome, unidade, preco_unitario, estoque, ativo FROM produtos"
            + (" WHERE ativo" if somente_ativos else "")
            + " ORDER BY lower(nome)"
        )
        rows = cur.fetchall()
    return _df(rows, {"id": "Int64", "nome": "object", "unidade": "object",
                      "preco_unitario": "float64", "estoque": "float64", "ativo": "bool"})


def criar_produto(cur, nome: str, unidade: str, preco: float | None) -> int:
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("Informe o nome do produto.")
    cur.execute("SELECT id FROM produtos WHERE lower(nome) = lower(%s)", (nome,))
    if cur.fetchone():
        raise ValueError(f"O produto '{nome}' já está cadastrado.")
    cur.execute(
        "INSERT INTO produtos (nome, unidade, preco_unitario) VALUES (%s, %s, %s) RETURNING id",
        (nome, unidade or "un", preco if preco else None),
    )
    return cur.fetchone()["id"]


def aplicar_edicoes_produtos(df: pd.DataFrame, edited: dict, added: list, deleted: list) -> list[str]:
    msgs: list[str] = []
    with cursor() as cur:
        for pos in deleted:
            pid = int(df.iloc[pos]["id"])
            cur.execute("SELECT EXISTS (SELECT 1 FROM itens_lista WHERE produto_id=%s)"
                        " OR EXISTS (SELECT 1 FROM movimentos_estoque WHERE produto_id=%s) AS usado",
                        (pid, pid))
            if cur.fetchone()["usado"]:
                cur.execute("UPDATE produtos SET ativo = FALSE WHERE id=%s", (pid,))
                msgs.append(f"'{df.iloc[pos]['nome']}' já foi usado em listas: foi inativado em vez de excluído.")
            else:
                cur.execute("DELETE FROM produtos WHERE id=%s", (pid,))
        for pos, mudancas in edited.items():
            pid = int(df.iloc[int(pos)]["id"])
            campos = {k: v for k, v in mudancas.items() if k in ("nome", "unidade", "preco_unitario", "ativo")}
            if "nome" in campos:
                campos["nome"] = (campos["nome"] or "").strip()
                if not campos["nome"]:
                    raise ValueError("O nome do produto não pode ficar vazio.")
            if not campos:
                continue
            sets = ", ".join(f"{k} = %s" for k in campos)
            cur.execute(f"UPDATE produtos SET {sets} WHERE id = %s", (*campos.values(), pid))
        for linha in added:
            if not (linha.get("nome") or "").strip():
                continue
            criar_produto(cur, linha["nome"], linha.get("unidade") or "un", linha.get("preco_unitario"))
    return msgs


# --------------------------------------------------------------------------- estoque
def _movimentar(cur, produto_id: int, delta: float, motivo: str, item_id: int | None = None) -> None:
    if not delta:
        return
    cur.execute("UPDATE produtos SET estoque = estoque + %s WHERE id = %s", (delta, produto_id))
    cur.execute(
        "INSERT INTO movimentos_estoque (produto_id, quantidade, motivo, item_lista_id) VALUES (%s, %s, %s, %s)",
        (produto_id, delta, motivo, item_id),
    )


def ajustar_estoque(produto_id: int, novo_valor: float, motivo: str = "Ajuste manual") -> None:
    with cursor() as cur:
        cur.execute("SELECT estoque FROM produtos WHERE id=%s FOR UPDATE", (produto_id,))
        atual = cur.fetchone()["estoque"]
        _movimentar(cur, produto_id, round((novo_valor or 0) - atual, 3), motivo)


def baixar_estoque(produto_id: int, quantidade: float) -> None:
    with cursor() as cur:
        _movimentar(cur, produto_id, -abs(quantidade), "Consumo (baixa manual)")


def movimentos_recentes(limite: int = 100) -> pd.DataFrame:
    with cursor() as cur:
        cur.execute(
            """SELECT m.criado_em, p.nome, m.quantidade, p.unidade, m.motivo
                 FROM movimentos_estoque m JOIN produtos p ON p.id = m.produto_id
                ORDER BY m.id DESC LIMIT %s""",
            (limite,),
        )
        return pd.DataFrame(cur.fetchall(), columns=["criado_em", "nome", "quantidade", "unidade", "motivo"])


# --------------------------------------------------------------------------- listas
def listar_listas(tipo: str) -> pd.DataFrame:
    with cursor() as cur:
        cur.execute(
            """SELECT l.id, l.referencia,
                      COUNT(i.id) AS itens,
                      COALESCE(SUM(i.quantidade * i.preco_unitario), 0) AS total
                 FROM listas l LEFT JOIN itens_lista i ON i.lista_id = l.id
                WHERE l.tipo = %s
                GROUP BY l.id ORDER BY l.referencia DESC""",
            (tipo,),
        )
        return pd.DataFrame(cur.fetchall(), columns=["id", "referencia", "itens", "total"])


def obter_ou_criar_lista(tipo: str, referencia: date, copiar_de: int | None = None) -> tuple[int, bool]:
    """Retorna (lista_id, criada_agora)."""
    with cursor() as cur:
        cur.execute(
            "INSERT INTO listas (tipo, referencia) VALUES (%s, %s) ON CONFLICT (tipo, referencia) DO NOTHING RETURNING id",
            (tipo, referencia),
        )
        row = cur.fetchone()
        if not row:
            cur.execute("SELECT id FROM listas WHERE tipo=%s AND referencia=%s", (tipo, referencia))
            return cur.fetchone()["id"], False
        lista_id = row["id"]
        if copiar_de:
            cur.execute(
                """INSERT INTO itens_lista (lista_id, produto_id, quantidade, preco_unitario)
                   SELECT %s, i.produto_id, i.quantidade, COALESCE(p.preco_unitario, i.preco_unitario)
                     FROM itens_lista i JOIN produtos p ON p.id = i.produto_id
                    WHERE i.lista_id = %s""",
                (lista_id, copiar_de),
            )
        return lista_id, True


def itens_da_lista(lista_id: int) -> pd.DataFrame:
    with cursor() as cur:
        cur.execute(
            """SELECT i.id, i.comprado, p.nome AS produto, i.quantidade, p.unidade,
                      i.preco_unitario, i.quantidade * i.preco_unitario AS subtotal
                 FROM itens_lista i JOIN produtos p ON p.id = i.produto_id
                WHERE i.lista_id = %s
                ORDER BY lower(p.nome)""",
            (lista_id,),
        )
        rows = cur.fetchall()
    return _df(rows, {"id": "Int64", "comprado": "bool", "produto": "object", "quantidade": "float64",
                      "unidade": "object", "preco_unitario": "float64", "subtotal": "float64"})


def _sincronizar_estoque_item(cur, item_id: int) -> None:
    cur.execute(
        "SELECT produto_id, quantidade, comprado, estoque_lancado FROM itens_lista WHERE id=%s FOR UPDATE",
        (item_id,),
    )
    it = cur.fetchone()
    alvo = it["quantidade"] if it["comprado"] else 0.0
    delta = round(alvo - it["estoque_lancado"], 3)
    if delta:
        motivo = f"Compra (lista, item #{item_id})" if delta > 0 else f"Estorno (lista, item #{item_id})"
        _movimentar(cur, it["produto_id"], delta, motivo, item_id)
        cur.execute("UPDATE itens_lista SET estoque_lancado=%s WHERE id=%s", (alvo, item_id))


def _regra_primeira_compra(cur, item_id: int) -> str | None:
    """Atualiza o preço do cadastro se o produto não tem preço ou se esta é a
    primeira compra dele. Retorna mensagem quando atualiza."""
    cur.execute(
        """SELECT i.produto_id, i.preco_unitario, i.comprado, p.preco_unitario AS preco_cad, p.nome
             FROM itens_lista i JOIN produtos p ON p.id = i.produto_id WHERE i.id=%s""",
        (item_id,),
    )
    it = cur.fetchone()
    preco = it["preco_unitario"] or 0
    if preco <= 0:
        return None
    atualizar = not it["preco_cad"]
    if not atualizar and it["comprado"] and preco != it["preco_cad"]:
        cur.execute(
            "SELECT EXISTS (SELECT 1 FROM itens_lista WHERE produto_id=%s AND comprado AND id<>%s) AS ja",
            (it["produto_id"], item_id),
        )
        atualizar = not cur.fetchone()["ja"]
    if atualizar and preco != it["preco_cad"]:
        cur.execute("UPDATE produtos SET preco_unitario=%s WHERE id=%s", (preco, it["produto_id"]))
        return f"Primeira compra de '{it['nome']}': preço do cadastro atualizado."
    return None


def _id_produto(cur, nome: str) -> int | None:
    cur.execute("SELECT id FROM produtos WHERE lower(nome)=lower(%s)", ((nome or "").strip(),))
    r = cur.fetchone()
    return r["id"] if r else None


def adicionar_itens(lista_id: int, produto_ids: list[int], quantidade: float = 1) -> list[str]:
    msgs = []
    with cursor() as cur:
        for pid in produto_ids:
            cur.execute(
                """INSERT INTO itens_lista (lista_id, produto_id, quantidade, preco_unitario)
                   SELECT %s, id, %s, COALESCE(preco_unitario, 0) FROM produtos WHERE id=%s
                   ON CONFLICT (lista_id, produto_id) DO NOTHING RETURNING id""",
                (lista_id, quantidade, pid),
            )
            if not cur.fetchone():
                cur.execute("SELECT nome FROM produtos WHERE id=%s", (pid,))
                msgs.append(f"'{cur.fetchone()['nome']}' já está nesta lista.")
    return msgs


def adicionar_produto_novo(lista_id: int, nome: str, unidade: str, preco: float, quantidade: float) -> None:
    with cursor() as cur:
        pid = criar_produto(cur, nome, unidade, preco)
        cur.execute(
            "INSERT INTO itens_lista (lista_id, produto_id, quantidade, preco_unitario) VALUES (%s,%s,%s,%s)",
            (lista_id, pid, quantidade or 1, preco or 0),
        )


def _remover_item(cur, item_id: int) -> None:
    """Remove o item da lista (a lista permanece), estornando o estoque lançado."""
    cur.execute("UPDATE itens_lista SET comprado=FALSE WHERE id=%s", (item_id,))
    _sincronizar_estoque_item(cur, item_id)
    cur.execute("DELETE FROM itens_lista WHERE id=%s", (item_id,))


def remover_itens(lista_id: int, item_ids: list[int]) -> int:
    with cursor() as cur:
        cur.execute("SELECT id FROM itens_lista WHERE lista_id=%s AND id = ANY(%s)", (lista_id, item_ids))
        ids = [r["id"] for r in cur.fetchall()]
        for item_id in ids:
            _remover_item(cur, item_id)
    return len(ids)


def aplicar_edicoes_lista(lista_id: int, df: pd.DataFrame, edited: dict, added: list, deleted: list) -> list[str]:
    msgs: list[str] = []
    with cursor() as cur:
        # remoções: estorna o estoque lançado e apaga o item (a lista permanece)
        for pos in deleted:
            _remover_item(cur, int(df.iloc[pos]["id"]))

        removidos = []
        for pos, mud in edited.items():
            item_id = int(df.iloc[int(pos)]["id"])
            if mud.get("remover"):
                _remover_item(cur, item_id)
                removidos.append(str(df.iloc[int(pos)]["produto"]))
                continue
            sets, vals = [], []
            if "produto" in mud and mud["produto"]:
                pid = _id_produto(cur, mud["produto"])
                if pid is None:
                    msgs.append(f"Produto '{mud['produto']}' não encontrado.")
                else:
                    cur.execute("SELECT 1 FROM itens_lista WHERE lista_id=%s AND produto_id=%s AND id<>%s",
                                (lista_id, pid, item_id))
                    if cur.fetchone():
                        msgs.append(f"'{mud['produto']}' já está nesta lista.")
                    else:
                        # troca de produto: estorna estoque do produto antigo antes
                        cur.execute("UPDATE itens_lista SET comprado=FALSE WHERE id=%s", (item_id,))
                        _sincronizar_estoque_item(cur, item_id)
                        sets.append("produto_id=%s"); vals.append(pid)
                        if "preco_unitario" not in mud:
                            cur.execute("SELECT COALESCE(preco_unitario,0) AS p FROM produtos WHERE id=%s", (pid,))
                            sets.append("preco_unitario=%s"); vals.append(cur.fetchone()["p"])
                        if "comprado" not in mud:
                            mud["comprado"] = bool(df.iloc[int(pos)]["comprado"])
            if "quantidade" in mud:
                sets.append("quantidade=%s"); vals.append(max(float(mud["quantidade"] or 0), 0))
            if "preco_unitario" in mud:
                sets.append("preco_unitario=%s"); vals.append(max(float(mud["preco_unitario"] or 0), 0))
            if "comprado" in mud:
                c = bool(mud["comprado"])
                sets.append("comprado=%s"); vals.append(c)
                sets.append("comprado_em = CASE WHEN %s THEN COALESCE(comprado_em, now()) ELSE NULL END"); vals.append(c)
            if sets:
                cur.execute(f"UPDATE itens_lista SET {', '.join(sets)} WHERE id=%s", (*vals, item_id))
                _sincronizar_estoque_item(cur, item_id)
                if m := _regra_primeira_compra(cur, item_id):
                    msgs.append(m)
        if removidos:
            msgs.append("Removido da lista: " + ", ".join(removidos))

        for linha in added:
            nome = linha.get("produto")
            if not nome:
                continue
            pid = _id_produto(cur, nome)
            if pid is None:
                msgs.append(f"Produto '{nome}' não encontrado.")
                continue
            cur.execute("SELECT COALESCE(preco_unitario,0) AS p FROM produtos WHERE id=%s", (pid,))
            preco_cad = cur.fetchone()["p"]
            preco = linha.get("preco_unitario")
            comprado = bool(linha.get("comprado") or False)
            cur.execute(
                """INSERT INTO itens_lista (lista_id, produto_id, quantidade, preco_unitario, comprado, comprado_em)
                   VALUES (%s,%s,%s,%s,%s, CASE WHEN %s THEN now() END)
                   ON CONFLICT (lista_id, produto_id) DO NOTHING RETURNING id""",
                (lista_id, pid, linha.get("quantidade") or 1, preco if preco is not None else preco_cad,
                 comprado, comprado),
            )
            r = cur.fetchone()
            if not r:
                msgs.append(f"'{nome}' já está nesta lista.")
                continue
            _sincronizar_estoque_item(cur, r["id"])
            if m := _regra_primeira_compra(cur, r["id"]):
                msgs.append(m)
    return msgs


# --------------------------------------------------------------------------- avulsas
def listar_avulsas() -> pd.DataFrame:
    with cursor() as cur:
        cur.execute(
            """SELECT id, comprado, descricao, categoria, quantidade, preco_unitario,
                      quantidade * preco_unitario AS subtotal, comprado_em::date AS comprado_em, observacao
                 FROM compras_avulsas ORDER BY comprado, criado_em DESC"""
        )
        rows = cur.fetchall()
    df = _df(rows, {"id": "Int64", "comprado": "bool", "descricao": "object", "categoria": "object",
                    "quantidade": "float64", "preco_unitario": "float64", "subtotal": "float64",
                    "comprado_em": "object", "observacao": "object"})
    df["comprado_em"] = pd.to_datetime(df["comprado_em"]).dt.date
    return df


def aplicar_edicoes_avulsas(df: pd.DataFrame, edited: dict, added: list, deleted: list) -> None:
    permitidos = ("descricao", "categoria", "quantidade", "preco_unitario", "observacao")
    with cursor() as cur:
        for pos in deleted:
            cur.execute("DELETE FROM compras_avulsas WHERE id=%s", (int(df.iloc[pos]["id"]),))
        for pos, mud in edited.items():
            item_id = int(df.iloc[int(pos)]["id"])
            sets, vals = [], []
            for k in permitidos:
                if k in mud:
                    v = mud[k]
                    if k in ("quantidade", "preco_unitario"):
                        v = max(float(v or 0), 0)
                    if k == "descricao" and not (v or "").strip():
                        raise ValueError("A descrição não pode ficar vazia.")
                    sets.append(f"{k}=%s"); vals.append(v)
            if "comprado" in mud:
                c = bool(mud["comprado"])
                sets.append("comprado=%s"); vals.append(c)
                sets.append("comprado_em = CASE WHEN %s THEN COALESCE(comprado_em, now()) ELSE NULL END"); vals.append(c)
            if sets:
                cur.execute(f"UPDATE compras_avulsas SET {', '.join(sets)} WHERE id=%s", (*vals, item_id))
        for linha in added:
            if not (linha.get("descricao") or "").strip():
                continue
            c = bool(linha.get("comprado") or False)
            cur.execute(
                """INSERT INTO compras_avulsas (descricao, categoria, quantidade, preco_unitario, comprado, comprado_em, observacao)
                   VALUES (%s,%s,%s,%s,%s, CASE WHEN %s THEN now() END, %s)""",
                (linha["descricao"].strip(), linha.get("categoria"), linha.get("quantidade") or 1,
                 linha.get("preco_unitario") or 0, c, c, linha.get("observacao")),
            )
