# Hugging Face Studio

[English](../README.md) · [Deutsch](README.de.md) · [Türkçe](README.tr.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [Français](README.fr.md) · [Português (Brasil)](README.pt-BR.md) · [日本語](README.ja.md) · 한국어 · [Русский](README.ru.md) · [العربية](README.ar.md) · [हिन्दी](README.hi.md)

**원하는 것을 말하면 내 컴퓨터가 만들어 줍니다.**

똑똑한 모델(Claude, GPT 또는 Gemini)이 작업을 계획하고 프롬프트를 작성합니다. 내 하드웨어에 맞게 고른 Hugging Face의 작은 공개 모델이 내 컴퓨터에서 작업을 수행합니다. 설치한 뒤에는 모든 것을 앱 안에서 할 수 있습니다.

![Explore](images/explore.png)

## 할 수 있는 일

- **만들기:** 이미지, 동영상, 음악, 내레이션, 3D 모델
- **이해하기:** 사진, 녹음, 문서, 표
- **조합하기:** 그리고, 배경을 지우고, 3D로 만들기를 한 문장으로
- **둘러보기:** 클릭 한 번으로 시작하는 50개 이상의 플로

## 예시

https://github.com/user-attachments/assets/880a428b-753e-4738-94e3-ad1c8d012e8f

[Thunder Rider (MP3)](https://github.com/burakerenel/hugging-face-studio/raw/main/docs/demo/thunder-rider.mp3)

다음 두 문장으로 AI가 만든 노래입니다:

> Make a 2-minute original 80s heavy metal song with English lyrics about riding through a storm at night, with crunchy guitar riffs, pounding drums and a gritty, high male voice. Give it a huge catchy chorus and a screaming guitar solo.

## 설치

Python 3.11~3.14, Git, 인터넷 연결이 필요합니다.

```bash
git clone https://github.com/burakerenel/hugging-face-studio.git
cd hugging-face-studio
python3 scripts/install.py        # Windows: py scripts\install.py
.venv/bin/hugging-face-studio        # Windows: .venv\Scripts\hugging-face-studio
```

설치 프로그램은 `.venv`를 만들고 NVIDIA GPU가 있으면 CUDA 버전의 PyTorch를 선택합니다. Apple Silicon은 Metal을 사용합니다. 그 밖의 컴퓨터는 CPU를 사용하므로 느립니다.

## 시작하기

1. **Settings**에서 계정을 연결합니다. 브라우저 로그인(Claude Console, ChatGPT, OpenRouter) 또는 API 키(Gemini, Grok, Z.ai 포함)를 사용할 수 있습니다. 제공업체에서 요금이 발생할 수 있습니다. + Ollama, LM Studio.
2. **Create**에 원하는 것을 쓰거나 **Explore**에서 예시를 고릅니다.
3. **Start**를 누릅니다. 필요한 모델은 처음 한 번 자동으로 내려받습니다.
4. **Processes**에서 진행 상황을 실시간으로 보고 결과를 저장합니다.

![Processes](images/process.png)

## 페이지 안내

- **Create:** 글이나 음성으로 입력하고, 파일을 첨부하고, 똑똑한 모델을 선택
- **Explore:** 준비된 플로와 일상적인 말로 직접 쓰는 플로
- **Processes:** 각 단계의 프롬프트, 모델, 결과
- **Personas:** 목소리와 캐릭터. 허락받은 목소리만 복제하세요
- **Knowledge:** 항상 적용할 정보와 규칙
- **Models:** 작업별 표준 모델
- **Tokens:** 사용량과 예상 비용
- **Storage** 및 **System:** 공간 정리와 실시간 하드웨어 상태

## 더 많은 기능

### Hugging Face의 모든 모델

**Hugging Face** 페이지에서 공개된 모든 모델을 검색하고, 내 컴퓨터에서 실행되는 모델과 예상 메모리를 확인할 수 있습니다. **I'm feeling lucky**는 실행 가능한 모델을 무작위로 골라 무언가를 만들어 줍니다.

![Hugging Face의 모든 모델](images/hugging-face.png)

![I'm feeling lucky](images/lucky.png)

### 여러 대의 컴퓨터

**Computers** 페이지에서는 이 컴퓨터가 생각하고, 같은 네트워크의 다른 컴퓨터가 작업합니다. 다른 컴퓨터에도 앱을 설치하고 **Let this computer help others**를 켠 다음, 표시된 코드를 여기에 입력하세요. 누가 무엇을 하는지 지도에 실시간으로 표시됩니다. 컴퓨터에 이름을 붙이고, 작업 종류를 나누고, 실행 중인 단계를 중단해 다른 컴퓨터에서 다시 시작할 수 있습니다.

![여러 대의 컴퓨터](images/cluster.png)

### Claude에서 사용하기

**Settings > Connect to Claude**는 앱을 MCP 서버로 Claude Desktop 또는 Claude Code에 추가합니다. Claude가 계획하고 로컬 모델이 작업합니다. 직접 켜기 전까지는 꺼져 있습니다.

## 모델 선택 방식

작업마다 표준 모델이 하나씩 정해져 있어 같은 요청에는 항상 같은 모델이 쓰입니다. **Models**에서 바꿀 수 있습니다. 요청에 다른 모델의 이름을 적으면 그 모델도 사용할 수 있습니다.

앱이 필요한 메모리를 측정해 내 컴퓨터에서 실행할 수 있는 모델만 제공합니다. pickle 파일과 모델 저장소의 사용자 지정 코드는 절대 불러오지 않습니다.

## 저장 공간

모델은 앱 폴더의 `models/`에, 결과는 `outputs/`에 저장됩니다. 환경 변수 `HUGGING_FACE_STUDIO_HOME`으로 두 위치를 함께 바꿀 수 있습니다. **Storage** 페이지에서 오래 쓰지 않은 모델을 삭제할 수 있습니다. 자동 정리는 직접 켜기 전까지 꺼져 있습니다.

## 개인정보 보호

연결한 똑똑한 모델에는 요청 내용, 하드웨어 요약, 모델 목록, 선택한 지식 베이스, 첨부 문서의 텍스트, 표의 열 이름과 처음 몇 행, 인식된 라벨과 받아쓴 내용이 전송됩니다. 설정에서 끄지 않으면 사진과 동영상의 작은 미리보기도 전송됩니다. 전체 미디어 파일과 로컬 모델은 내 컴퓨터에 남습니다. 키는 macOS 키체인 또는 Windows 자격 증명 관리자에 저장됩니다.

연결된 컴퓨터에는 해당 컴퓨터가 실행하는 단계의 파일과 프롬프트만 로컬 네트워크를 통해 암호화되어 전송됩니다. Claude 연결이 켜져 있는 동안 Claude는 결과를 읽고, 사용자가 지정한 파일을 사용할 수 있습니다.

## 현재 상태

초기 버전이며 16GB Apple M3에서 테스트했습니다. 설치와 실행은 NVIDIA GTX 1650 Ti(4GB)가 있는 Windows 11에서도 확인했으며, 설치 스크립트가 CUDA 버전의 PyTorch를 선택했습니다. Windows와 NVIDIA GPU에서의 생성은 아직 테스트하지 않았습니다. 화면은 영어와 튀르키예어로 제공됩니다. 여러 대의 컴퓨터를 사용하는 기능은 아직 Mac 한 대의 개별 프로세스 사이에서만 테스트했습니다.

## 라이선스

Apache-2.0. 모델마다 별도의 라이선스가 있으니 결과를 사용하기 전에 확인하세요. 이 프로젝트는 독립적인 커뮤니티 프로젝트이며 Hugging Face와 제휴 관계가 없습니다.

*이 번역은 AI로 작성했습니다. 수정 제안을 환영합니다. 기준이 되는 문서는 [영어판](../README.md)입니다.*
