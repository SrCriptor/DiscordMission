<div align="center">

# 🎮 DiscordMission

Painel web e sistema automatizado de **transmissão (*stream*), presença e telemetria de horas de jogo** para Discord, preparado para execução contínua via container **Docker**.

</div>

---

## 📂 Estrutura do Projeto

| Arquivo / Pasta | Descrição |
| :--- | :--- |
| 🖥️ [`panel.py`](./panel.py) | Servidor e painel web principal para controle, monitoramento e gerenciamento das missões e transmissões. |
| 📡 [`stream.py`](./stream.py) | Motor de transmissão contínua de vídeo H.264/Opus (Go Live) com presença de jogo (**Forza Horizon 5** por padrão), telemetria de horas jogadas (`/science`) e suporte a conta visualizadora (*Alt Viewer*). |
| 🎬 [`assets/`](./assets) | Diretório de mídia contendo o arquivo de vídeo base (`video.mp4`) utilizado nas transmissões. |
| 🐳 [`Dockerfile`](./Dockerfile) | Configuração de container para deploy contínuo em plataformas como Render, Railway ou VPS. |
| 📦 [`requirements.txt`](./requirements.txt) | Lista de dependências Python necessárias para rodar o projeto. |

---

## ⚙️ Variáveis de Ambiente (Opcional)

Você pode personalizar o jogo exibido no perfil e contabilizado na telemetria sem alterar o código configurando estas variáveis:

- `GAME_NAME`: Nome do jogo exibido no status e enviado na telemetria (padrão: `Forza Horizon 5`).
- `GAME_APP_ID`: Application ID oficial do jogo no Discord (padrão: `905961880789590076`).
- `GAME_EXE`: Executável alternativo usado quando o catálogo do Discord não fornecer um para o jogo (padrão: `ForzaHorizon5.exe`).

No Secret File `session.json` do Render, adicione a seção `admin` ao objeto existente, sem substituir os demais campos. Exemplo da estrutura:

```json
{
  "admin": {
    "username": "seu-login",
    "password": "sua-senha"
  }
}
```

Não publique nem comite o `session.json`. A sessão do painel admin expira após uma hora. No login, a primeira letra do usuário não diferencia maiúsculas de minúsculas; o restante do usuário e a senha diferenciam.

O endereço `/` mostra um resumo público da transmissão: estado da live, duração da sessão, espectadores, processo e tempo ativo do painel. Ele não exibe credenciais, logs ou detalhes de conexão. O endereço `/admin` exige login e mostra métricas e logs de diagnóstico; campos reconhecidos de token e cookie são redigidos nos logs. Não use os logs para armazenar ou compartilhar credenciais.

---

## 🚀 Como Executar

### Localmente (Python)
1. Instale as dependências:
   ```bash
   pip install -r requirements.txt
   ```
2. Inicie o painel web:
   ```bash
   python panel.py
   ```

### Via Docker
1. Construa a imagem do container:
   ```bash
   docker build -t discord-mission .
   ```
2. Execute o container mapeando a porta configurada:
   ```bash
   docker run -p 8080:8080 discord-mission
   ```

---

## ⚖️ Disclaimer / Aviso Legal

- Este projeto tem fins estritamente educacionais e de automação pessoal. Use por sua conta e risco e nunca exponha tokens ou credenciais em repositórios públicos.
---

## 🙏 Créditos

- Baseado no motor de transmissão e telemetria desenvolvido por **[sonuworks/discord-badge-maximizer](https://github.com/sonuworks/discord-badge-maximizer)**.
