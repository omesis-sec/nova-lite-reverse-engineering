# Painel de bateria e instalador do dongle do Nova Lite

[English version](README.md)

Programa não oficial para Windows, para o GameSir Nova Lite usado com o dongle USB. Está em português, inglês,
espanhol, alemão e chinês simplificado.

- **Painel**: nível da bateria perto do relógio, histórico, tempo restante, tempo até a carga completa, estimativa da saúde
  da bateria, aviso de bateria baixa, avisos quando o controle conecta ou desconecta e teste dos botões, dos analógicos e da
  vibração, com um teste de circularidade de cada analógico. Com o controle ligado pelo cabo, muda a zona morta de cada
  analógico e o turbo de cada botão. Também funciona com o controle por Bluetooth, em que o nível vem em faixas de 10%.
- **Instalador**: instala o firmware oficial no dongle, com ou sem o patch de bateria.

O firmware original do dongle não informa a bateria, por isso ver a bateria pelo dongle exige o patch, assim
como os avisos de conexão. O firmware do controle não é modificado; pelo cabo, o painel só muda os ajustes de zona morta e
turbo, que HOME + START no controle volta aos de fábrica.

## O que você precisa ter

Windows de 64 bits; foi testado no Windows 11. Não é preciso instalar mais nada.

| Para | Você precisa de |
|---|---|
| Ver a bateria pelo dongle | Dongle com o patch de bateria |
| Ver a bateria por Bluetooth | Controle no modo Bluetooth (**HOME + B**), pareado como "Wireless Controller". Sem dongle nem patch |
| Testar o controle | Modo XInput, ou Bluetooth como acima |
| Mudar a zona morta e o turbo | Controle ligado ao PC por um cabo USB de dados, no modo XInput |
| Instalar o firmware ou o patch | Dongle, internet e permissão de administrador |

**Você não precisa procurar firmware nem DLL.** O instalador baixa para você.

## Antes de começar

> [!WARNING]
> Gravar firmware pode inutilizar o dongle, e talvez não haja como recuperá-lo. Provavelmente também anula a garantia. O risco é seu.

- Só o firmware **V16** do dongle é aceito. Qualquer outro arquivo é recusado.
- Não desconecte o dongle durante a gravação.
- O programa não tem assinatura digital, então o Windows pode mostrar um aviso do SmartScreen.

## Como instalar o firmware

Extraia o zip, abra `NovaLite.exe`, vá em **Dongle** e clique em **Instalar firmware**. Para incluir o patch de bateria, ative-o no rodapé da primeira etapa. Só
a etapa de gravação pede permissão de administrador.

O firmware e a ferramenta de gravação (`jl_firmware_upgrade_x64.dll`) são da GameSir e da JieLi, por isso não estão no zip. O instalador
baixa os dois dos endereços que estão na [página de atualização da GameSir](https://shop.gamesir.com/pages/nova-lite-dongle-and-controller-manual-firmware-update-tutorial)
e só aceita exatamente os arquivos que conhece.

Sem internet, baixe em outro computador:

1. [O firmware oficial V16 do dongle](https://cdn.shopify.com/s/files/1/2241/8433/files/T4N_dog_V16_update_2025-07-16.ufw), um arquivo `.ufw`. Na primeira etapa, escolha **Arquivo do meu computador**.
2. [O atualizador manual da GameSir](https://doc.xiaoji.com/ueditor/php/upload/file/20231208/1702035432333431.zip) (35 MB), que contém a DLL. Extraia. Quando o download da ferramenta falhar, clique em
   **Escolher pasta…** e selecione a pasta extraída.

## Como desinstalar

Desative **Iniciar com o Windows** nos ajustes, saia pelo ícone perto do relógio e apague a pasta do programa. Os dados ficam em
`%LOCALAPPDATA%\NovaLitePainel` e `%LOCALAPPDATA%\NovaLiteInstalador`.

Para tirar o patch do dongle, instale o firmware de novo com o patch desativado.

## Proteções

- O instalador só grava arquivos com SHA-256 conhecido: o V16 original ou o patch testado em hardware real.
- Ele para se encontrar o controle em vez do dongle, mais de um aparelho ou um arquivo que não corresponde ao aparelho.
- O painel só envia três consultas de leitura ao dongle e, durante o teste, a vibração. Para distinguir o dongle do controle ligado pelo cabo, que o Windows vê como iguais, ele antes manda a cada um uma consulta de leitura. Pelo cabo, o controle só tem os ajustes lidos, e gravados ou salvos quando você clica em **Aplicar**, **Desfazer** ou **Salvar**. As leituras da bateria ficam no seu computador.
- Só usa a internet para baixar esses dois arquivos e, quando você clica em **Procurar atualizações**, para consultar a versão mais recente no GitHub.

## Saúde da bateria

O controle só informa a tensão, em forma de porcentagem, então não dá para medir a capacidade real. O painel mede quanto tempo a
bateria leva para ir de 80% a 30% e compara com as três primeiras descargas medidas. Se a bateria já estava gasta nessa época, esse
desgaste não aparece.

## Rodar pelo código

Requer Python 3.13 e [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run python -m novalite.ui_painel
uv run pytest
uv run python packaging/build.py
```

Os testes que precisam do firmware original são pulados se `NOVALITE_DONGLE_UFW` não apontar para ele.

## Licença

Apache-2.0. Os componentes incluídos na release estão em [THIRD_PARTY.md](THIRD_PARTY.md).
