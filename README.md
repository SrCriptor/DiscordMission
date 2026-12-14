<div align="center">

<img src="./assets/logo.png" alt="DiscordMission Logo" width="110" />

# 🎮 DiscordMission

**Painel web e motor automatizado de transmissão (*Go Live*), presença e telemetria de horas de jogo para Discord — pronto para rodar 24/7 via Docker.**

[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://docker.com)
[![Render](https://img.shields.io/badge/Render-24%2F7-46E3B7?style=for-the-badge&logo=render&logoColor=black)](https://render.com)
[![Project Creator](https://img.shields.io/badge/GitHub-sonuworks-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/sonuworks/discord-badge-maximizer)

</div>

---

## ✨ Recursos Principais

- **📡 Transmissão Contínua (Go Live):** Streaming real de vídeo `H.264` e áudio `Opus` em loop com suporte a criptografia **DAVE E2EE** e auto-reconexão 24/7.
- **⚡ Farm Duplo Simultâneo:** Acumula horas de transmissão (*Streaming Badge*) e horas jogadas via telemetria oficial (`/science`) ao mesmo tempo.
- **👀 Conta Visualizadora Automatizada (*Alt Viewer*):** Conecta uma conta secundária automaticamente no canal de voz via `Opcode 20` para validar a contagem de horas.
- **🖥️ Painel Web + Área Administrativa:** Status ao vivo, monitoramento de progresso dos níveis (1 a 10), tempo estimado (ETA), alertas via Webhook e login protegido.

---

## 📂 Estrutura do Projeto

| Arquivo / Pasta | Descrição |
| :--- | :--- |
| 🖥️&nbsp;[`panel.py`](./panel.py) | Servidor HTTP, painel público de status, dashboard administrativo protegido, watchdog e notificações por Webhook. |
| 📡&nbsp;[`stream.py`](./stream.py) | Motor principal de Gateway, Voz, Go Live (`H.264/Opus`), presença de jogo (**Forza Horizon 5** por padrão) e telemetria `/science`. |
| 🎬&nbsp;[`assets/`](./assets) | Mídia base da transmissão (`video.mp4`), logo do painel (`logo.png`) e avatar dos webhooks. |
| 🐳&nbsp;[`Dockerfile`](./Dockerfile) | Receita de build com Python e FFmpeg pré-configurados para deploy contínuo em nuvem. |
| 📦&nbsp;[`requirements.txt`](./requirements.txt) | Dependências Python necessárias (`cryptography`, `dave.py`, etc.). |

---

## ⚙️ Configuração e Variáveis de Ambiente

Você pode personalizar o jogo ativo e as credenciais usando **Variáveis de Ambiente** (no painel do Render) ou diretamente no arquivo **`session.json`**.

> [!NOTE]
> **Ordem de prioridade:** `Variáveis de Ambiente` ➔ `session.json` ➔ `Padrão (Forza Horizon 5)`.  
> Os valores padrão só entram em ação quando nenhuma das três chaves abaixo é informada.

### 🎮 Seleção de Jogo (Opcional)

| Chave | Descrição | Exemplo |
| :--- | :--- | :--- |
| `GAME_NAME` | Nome exibido no perfil do Discord, painel web e webhook. | `"Valorant"` |
| `GAME_APP_ID` | ID oficial da aplicação no catálogo do Discord. | `"700136079562375258"` |
| `GAME_EXE` | Nome ou caminho do executável do jogo. | `"VALORANT-Win64-Shipping.exe"` |

> [!TIP]
> **Busca Inteligente no Catálogo:** Basta preencher **uma** das chaves acima (na ordem de precisão: `ID` ➔ `EXE` ➔ `Nome`) que o sistema consulta a API do Discord e completa o restante automaticamente — ignorando diferenças de pastas, maiúsculas ou extensão `.exe`. Se o jogo não existir no catálogo oficial, os seus valores customizados são mantidos sem conflito.

### 🔐 Credenciais & `session.json` (Secret File)

No **Render** (em *Secret Files* ➔ `session.json`) ou localmente na raiz do projeto, configure suas credenciais e a seção `admin` no mesmo objeto JSON, sem apagar os campos gerados pelo sistema:

```json
{
  "GAME_NAME": "Valorant",
  "admin": {
    "username": "seu-login",
    "password": "sua-senha"
  }
}
```

---

## 🚀 Como Executar

### ☁️ Em Nuvem (Render — Recomendado)

1. Conecte este repositório no **[Render](https://render.com)** como um **Web Service**.
2. Selecione o ambiente **Docker** (o deploy usará o [`Dockerfile`](./Dockerfile) automaticamente).
3. Adicione o Secret File `session.json` (e, se quiser, `DISCORD_WEBHOOK` nas variáveis de ambiente).
4. Clique em **Deploy**.

### 💻 Localmente (Python)

```bash
# 1. Instale as dependências
pip install -r requirements.txt

# 2. Inicie o painel web e o motor de transmissão
python panel.py
```

### 🐳 Via Docker

```bash
# 1. Construa a imagem do container
docker build -t discord-mission .

# 2. Execute mapeando a porta configurada
docker run -p 10000:10000 discord-mission
```

---

## ⚖️ Disclaimer / Aviso Legal

> [!WARNING]
> Este projeto tem fins **estritamente educacionais e de automação pessoal**. O uso de *self-bots* ou automação em contas de usuário viola os Termos de Serviço do Discord. Utilize por sua conta e risco e **nunca exponha tokens ou o arquivo `session.json` em repositórios públicos**.

---

## 🙏 Créditos

- Baseado no motor de transmissão e telemetria desenvolvido por **[sonuworks/discord-badge-maximizer](https://github.com/sonuworks/discord-badge-maximizer)**.
