# Hugging Face Studio

[English](../README.md) · [Deutsch](README.de.md) · [Türkçe](README.tr.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [Français](README.fr.md) · Português (Brasil) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Русский](README.ru.md) · [العربية](README.ar.md) · [हिन्दी](README.hi.md)

**Diga o que você quer e o seu computador faz.**

Um modelo inteligente (Claude, GPT ou Gemini) planeja o trabalho e escreve os prompts. Modelos pequenos e abertos do Hugging Face, escolhidos para o seu hardware, executam tudo na sua própria máquina. Depois da instalação, tudo acontece dentro do aplicativo.

![Explore](images/explore.png)

## O que dá para fazer

- **Criar:** imagens, vídeos, músicas, narrações, modelos 3D
- **Entender:** fotos, gravações, documentos, tabelas
- **Combinar:** desenhar, recortar e transformar em 3D em uma só frase
- **Explorar:** mais de 50 fluxos prontos que começam com um clique

## Exemplo

https://github.com/user-attachments/assets/880a428b-753e-4738-94e3-ad1c8d012e8f

[Thunder Rider (MP3)](https://github.com/burakerenel/hugging-face-studio/raw/main/docs/demo/thunder-rider.mp3)

Música gerada por IA a partir destas duas frases:

> Make a 2-minute original 80s heavy metal song with English lyrics about riding through a storm at night, with crunchy guitar riffs, pounding drums and a gritty, high male voice. Give it a huge catchy chorus and a screaming guitar solo.

## Instalação

Você precisa do Python 3.11 a 3.14, do Git e de conexão com a internet.

```bash
git clone https://github.com/burakerenel/hugging-face-studio.git
cd hugging-face-studio
python3 scripts/install.py        # Windows: py scripts\install.py
.venv/bin/hugging-face-studio        # Windows: .venv\Scripts\hugging-face-studio
```

O instalador cria `.venv` e escolhe a versão CUDA do PyTorch quando encontra uma placa NVIDIA. O Apple Silicon usa Metal. Outras máquinas usam o processador, o que é lento.

## Primeiros passos

1. Abra **Settings** e conecte uma conta: login pelo navegador (Claude Console, ChatGPT, OpenRouter) ou chave de API (Gemini, Grok, Z.ai também). O provedor pode cobrar pelo uso. + Ollama, LM Studio.
2. Escreva o que você quer em **Create** ou escolha um exemplo em **Explore**.
3. Clique em **Start**. Os modelos necessários são baixados sozinhos na primeira vez.
4. Acompanhe ao vivo em **Processes** e salve o resultado.

![Processes](images/process.png)

## As páginas

- **Create:** escreva ou fale, anexe arquivos e escolha o modelo inteligente
- **Explore:** fluxos prontos e os seus, descritos com as suas palavras
- **Processes:** o prompt, o modelo e o resultado de cada etapa
- **Personas:** vozes e personagens. Clone apenas vozes que você tem permissão para usar
- **Knowledge:** informações e regras que valem sempre
- **Models:** o modelo padrão de cada tarefa
- **Tokens:** consumo e custo estimado
- **Storage** e **System:** liberar espaço e ver a carga da máquina ao vivo

## E tem mais

### Todos os modelos do Hugging Face

Na página **Hugging Face**, pesquise todos os modelos públicos e veja quais rodam no seu computador, com a memória estimada. **I'm feeling lucky** sorteia um modelo adequado e cria algo com ele.

![Todos os modelos do Hugging Face](images/hugging-face.png)

![I'm feeling lucky](images/lucky.png)

### Vários computadores

Na página **Computers**, este computador pensa e os outros da sua rede fazem o trabalho. Instale o aplicativo também no outro, ative **Let this computer help others** e digite aqui o código exibido. O mapa mostra ao vivo quem faz o quê. Você pode dar nomes, distribuir tipos de trabalho e interromper uma etapa para reiniciá-la em outro computador.

![Vários computadores](images/cluster.png)

### Usar pelo Claude

**Settings > Connect to Claude** adiciona o aplicativo como servidor MCP ao Claude Desktop ou ao Claude Code. O Claude planeja e seus modelos locais trabalham. Fica desligado até você ativar.

## Como os modelos são escolhidos

Cada tarefa tem um único modelo padrão, então o mesmo pedido usa sempre os mesmos modelos. Você pode trocá-lo em **Models**. Se citar outro modelo pelo nome no pedido, ele também poderá ser usado.

O aplicativo mede a memória necessária e só oferece modelos que cabem na sua máquina. Arquivos pickle e código próprio dos repositórios de modelos nunca são carregados.

## Armazenamento

Os modelos ficam em `models/` e os resultados em `outputs/`, na pasta do aplicativo. A variável de ambiente `HUGGING_FACE_STUDIO_HOME` muda o local de ambos. A página **Storage** apaga modelos que não são usados há muito tempo. A limpeza automática fica desligada até você ativá-la.

## Privacidade

O modelo inteligente conectado recebe o seu pedido, um resumo do hardware, a lista de modelos, a base de conhecimento escolhida, o texto dos documentos anexados, as colunas e primeiras linhas das tabelas, e os rótulos e transcrições obtidos. Pequenas prévias de fotos e vídeos também são enviadas, a menos que você desative isso nas configurações. Os arquivos de mídia completos e os modelos locais ficam no seu computador. As chaves são guardadas nas Chaves do macOS ou no Gerenciador de Credenciais do Windows.

Os computadores conectados recebem apenas os arquivos e prompts das etapas que executam, criptografados e pela rede local. Enquanto a conexão com o Claude estiver ativa, ele pode ler os resultados e usar os arquivos que você indicar.

## Situação

Versão inicial, testada em um Apple M3 com 16 GB. A instalação e a abertura do app também funcionam no Windows 11 com uma NVIDIA GTX 1650 Ti (4 GB), onde o instalador escolheu a versão CUDA do PyTorch. A geração no Windows e com placas NVIDIA ainda não foi testada. A interface está em inglês e turco. O uso de vários computadores só foi testado até agora entre processos separados em um único Mac.

## Licença

Apache-2.0. Cada modelo tem a sua própria licença; confira antes de usar os resultados. Este é um projeto comunitário independente, sem vínculo com o Hugging Face.

*Tradução feita com IA. Correções são bem-vindas. A versão de referência é a [em inglês](../README.md).*
