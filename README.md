# 🛒 Lista de Compras

App em **Python + Streamlit** com banco **PostgreSQL (Neon)**, para usar no celular dentro do mercado:
checklist do que comprar e quanto você vai gastar antes de chegar ao caixa. Não tem login.

## Telas
| Tela | O que faz |
|---|---|
| **Semana** | Uma lista por semana. Marque ✅ ao pôr no carrinho; os cards mostram *No carrinho*, *Falta comprar* e *Total*. |
| **Mês** | Uma lista por mês, independente das semanais. |
| **Avulsas** | Compras maiores (sofá, computador, carro…). Não entram no cadastro nem no estoque. |
| **Produtos** | Cadastro: nome, unidade e preço unitário de referência. |
| **Estoque** | Quantidade em casa, baixa de consumo, ajuste manual e histórico de movimentações. |

## Regras
- Listas semanais e mensais **não podem ser apagadas**, só os itens delas. O bloqueio também existe no banco (trigger).
- O preço editado na lista vale **só para aquela lista**. O cadastro só é atualizado automaticamente
  quando o produto não tem preço ou na **primeira compra** do produto.
- Marcar ✅ **lança a quantidade no estoque**. Desmarcar, mudar a quantidade ou remover o item estorna a diferença.
- Ao criar uma lista é possível copiar os produtos de outra lista, com os preços atuais do cadastro.

## Rodar localmente
```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # e preencha a URL do banco
streamlit run app.py
```
As tabelas são criadas automaticamente na primeira execução.

## Publicar no Streamlit Community Cloud
1. Aponte o app para este repositório, arquivo `app.py`.
2. Em **Settings → Secrets**, cole:
   ```toml
   [database]
   url = "postgresql://..."
   ```
3. Como não há login, quem tiver o link pode ver e editar. Não divulgue o link.

> `.streamlit/secrets.toml` está no `.gitignore`. **Nunca** versione a senha do banco.
