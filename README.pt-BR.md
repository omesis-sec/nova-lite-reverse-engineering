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

Um programa para Windows que mostra a bateria do Nova Lite perto do relógio e instala os patches deste projeto. Está em português,
inglês, espanhol, alemão e chinês simplificado.

**[Baixe a versão mais recente](https://github.com/omesis-sec/nova-lite-reverse-engineering/releases/latest)**, extraia o zip e abra
o `NovaLite.exe`. Não é preciso instalar mais nada.

- Mostra a bateria do controle perto do relógio, com histórico, tempo restante, tempo até a carga completa e aviso de bateria baixa.
- Avisa quando o controle conecta ou desconecta.
- Testa os botões, os analógicos, os gatilhos e a vibração.
- Com o controle no cabo, mostra a bateria enquanto ele carrega e ajusta a zona morta dos analógicos e dos gatilhos e o turbo de
  cada botão.
- Mostra a versão do dongle e do controle e os patches que o app gravou.
- Instala o firmware oficial da GameSir no dongle e no controle, com os patches abaixo, se você quiser.

### Patches

Todos são opcionais e vêm desligados. O instalador baixa o firmware oficial da página da GameSir e aplica só o que você marcar; nem
o firmware nem a ferramenta de gravação ficam neste repositório. Para tirar um patch, instale o firmware de novo sem ele.

| Patch | Aparelho | O que muda | Testado no aparelho |
|---|---|---|---|
| Bateria | Dongle | O dongle passa a informar a bateria do controle ao PC. Sem ele, o app mostra a bateria só com o controle no cabo, ou por Bluetooth em faixas de 10%. | Sim |
| Bloquear o atalho do turbo | Controle | M + botão não liga mais o turbo por engano. O turbo continua no app, pelo cabo. | Sim |
| LED: alertas em degraus | Controle | O LED fica na cor do modo e pisca duas vezes para avisar a bateria: uma única vez com 50%, depois a cada 5 min a partir de 25% e a cada 90 s a partir de 10%. | Não |
| LED: cor pela bateria | Controle | A cor do LED mostra o nível e muda aos poucos, de verde para amarelo e vermelho. Só pisca com 10% ou menos, a cada 90 s. | Gravado; a versão anterior foi observada seguindo a bateria |

Os dois modos de LED não vão juntos; qualquer um combina com o bloqueio do turbo. Nenhum patch muda o desligamento que protege a
bateria quando ela acaba.

> [!WARNING]
> Gravar firmware tem risco. O dongle pode ficar inutilizável e, se a gravação no controle falhar, talvez só dê para recuperá-lo
> abrindo. Até agora o programa foi testado com um dongle e um controle, em um PC com Windows 11. Leia o
> [README do aplicativo](app/README.pt-BR.md) antes de instalar.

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
