# GameSir Nova Lite: engenharia reversa de um controle sem fio

[English version](README.md)

Eu queria ver no PC a bateria do meu controle. O controle sabia o nível, mas o dongle USB não passava a informação adiante. Um
patch pequeno no firmware resolveu isso em uma noite.

Depois disso, o projeto deixou de ser só sobre a bateria. Em mais quatro dias, o firmware dos dois aparelhos foi decompilado por
inteiro, apesar da pouca documentação pública sobre os processadores.

```mermaid
flowchart LR
    C["Controle<br/>sabe o nível da bateria"] <-->|"Bluetooth LE"| D["Dongle USB<br/>não repassava a pergunta"]
    D <-->|"USB: botões e analógicos"| P["PC"]
    D <-->|"USB: comandos do fabricante"| P
```

**[Leia o estudo de caso](docs/estudo-de-caso.md)**

## O aplicativo

A correção da bateria virou um programa para Windows que outros donos do Nova Lite podem usar. Baixe o zip da
[versão mais recente](https://github.com/omesis-sec/nova-lite-reverse-engineering/releases/latest), extraia e abra o `NovaLite.exe`. Não
é preciso instalar mais nada. Ele está em português, inglês, espanhol, alemão e chinês simplificado.

- Nível da bateria perto do relógio, com histórico, tempo restante, tempo até a carga completa, estimativa da saúde da bateria e
  aviso de bateria baixa com o tempo que resta.
- Aviso quando o controle conecta ou desconecta.
- Teste dos botões, dos analógicos, dos gatilhos e da vibração, e teste de circularidade de cada analógico.
- Com o controle ligado pelo cabo, a zona morta de cada analógico e o turbo de cada botão.
- Instalador que grava o firmware oficial da GameSir: o V16 no dongle, com ou sem o patch de bateria, e o V70 no controle, com
  patches opcionais que bloqueiam o atalho do turbo ou fazem o LED mostrar o nível da bateria. O firmware e a ferramenta de
  gravação não estão neste repositório: o instalador os baixa dos endereços da página de atualização da GameSir.

Pelo dongle, a bateria e os avisos de conexão exigem o patch. Com o controle pareado por Bluetooth (HOME + B), eles funcionam sem dongle
nem patch, mas a bateria vem em faixas de 10%. Gravar firmware pode deixar o dongle inutilizável e, se a gravação no controle falhar,
não há garantia de recuperá-lo sem abri-lo. Até agora o programa só foi testado com um dongle e um controle, em um PC com Windows 11.
Leia o [README do aplicativo](app/README.pt-BR.md) antes de instalar.

## Resultado

| | Controle | Dongle |
|---|---:|---:|
| Chip | JieLi AC695X (pi32v2) | JieLi AC632N (q32s) |
| Funções decompiladas | 2.551 | 1.474 |
| Falhas do decompilador | 0 | 0 |
| Funções com nome | 100% | 100% |
| Parâmetros com nome | 93% | 86% |

**Ferramentas:** Ghidra, Java, Python e Claude Code.

## O que há aqui

| Pasta | Conteúdo |
|---|---|
| [`docs/`](docs) | O [estudo de caso](docs/estudo-de-caso.md), o [mapa do firmware](docs/mapa-do-firmware.md) e o [protocolo do fabricante](docs/protocol.md) (em inglês) |
| [`app/`](app) | O código-fonte do [aplicativo](#o-aplicativo), com os testes e o script que gera o zip |
| [`ghidra/`](ghidra) | Correções do módulo JieLi e os scripts de análise |
| [`symbols/`](symbols) | Nomes de funções, parâmetros e dados, por endereço |

Não há firmware neste repositório, e o único código decompilado é um trecho curto no estudo de caso. Para usar os nomes, é preciso ter a sua
própria cópia do firmware (dongle V16, controle V70). Os nomes são interpretações, feitas sem acesso ao código-fonte, e servem para ler o
firmware, não para recompilá-lo.

## Créditos

Este trabalho se apoia na pesquisa sobre JieLi de [kagaimiq](https://github.com/kagaimiq) (Andrey Grigoryev), Damien Cauquil, da
[Quarkslab](https://github.com/quarkslab/ghidra-jieli), [aleph-void](https://github.com/aleph-void/AV-Ghidra-SLEIGH-JieLi-PI32) e
[Julius Vitkauskas](https://github.com/jvitkauskas/pi32v2-isa). Os detalhes estão em [NOTICE](NOTICE).

Licença [Apache 2.0](LICENSE). Projeto independente, sem vínculo com a GameSir ou a JieLi. Alterar o firmware de um aparelho pode
estragá-lo.
