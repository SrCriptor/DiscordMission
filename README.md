<div align="center">

# 🎮 DiscordMission

Painel web e sistema automatizado de **transmissão (*stream*), presença e telemetria de horas de jogo** para Discord, preparado para execução contínua via container **Docker**.

</div>

---

## 📂 Estrutura do Projeto

| Arquivo / Pasta | Descrição |
| :----------------------- | :--- |
| 🖥️&nbsp;[`panel.py`](./panel.py) | Servidor e painel web principal para controle, monitoramento e gerenciamento das missões e transmissões. |
| 📡&nbsp;[`stream.py`](./stream.py) | Motor de transmissão contínua de vídeo H.264/Opus (Go Live) com presença de jogo (**Forza Horizon 5** por padrão), telemetria de horas jogadas (`/science`) e suporte a conta visualizadora (*Alt Viewer*). |
| 🎬&nbsp;[`assets/`](./assets) | Diretório de mídia contendo o arquivo de vídeo base (`video.mp4`) utilizado nas transmissões. |
| 🐳&nbsp;[`Dockerfile`](./Dockerfile) | Configuração de container para deploy contínuo em plataformas como Render, Railway ou VPS. |
| 📦&nbsp;[`requirements.txt`](./requirements.txt) | Lista de dependências Python necessárias para rodar o projeto. |

---


## ⚙️ Variáveis de Ambiente (Opcional)

Você pode personalizar o jogo da missão sem alterar o código. O sistema consulta o catálogo oficial do Discord e sincroniza automaticamente os dados faltantes ou divergentes:

- `GAME_NAME` *(Prioridade)*: Nome do jogo exibido no perfil, painel e webhook (padrão: `Forza Horizon 5`). Define e corrige automaticamente o ID e o executável correspondentes.
- `GAME_APP_ID`: Application ID oficial do jogo no Discord. Utilizado como identificador principal caso `GAME_NAME` não seja informado.
- `GAME_EXE`: Executável alternativo (*fallback*) acionado apenas quando o catálogo do Discord não fornecer um processo padrão para o jogo.


No Secret File `session.json` do Render, adicione a seção `admin` ao objeto existente, sem substituir os demais campos. Exemplo da estrutura:

```json
{
  "admin": {
    "username": "seu-login",
    "password": "sua-senha"
  }
}
```
---

## 🚀 Como Executar

### Em Nuvem (Render — Recomendado)
1. Faça um fork ou conecte este repositório no **Render** como um **Web Service**.
2. Selecione o ambiente **Docker** (ele utilizará automaticamente o `Dockerfile` do projeto).
3. Configure as variáveis de ambiente necessárias e clique em **Deploy**.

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
