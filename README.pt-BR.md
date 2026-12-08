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
| [`app/`](app) | Programa para Windows que mostra a bateria e instala o patch. [Baixar](https://github.com/omesis-sec/nova-lite-reverse-engineering/releases/latest) |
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
