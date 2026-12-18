# Painel de bateria e instalador de firmware do Nova Lite

[English version](README.md)

Programa não oficial para Windows, para o controle GameSir Nova Lite e o dongle USB dele. Está em português, inglês,
espanhol, alemão e chinês simplificado.

- **Painel**: nível da bateria perto do relógio, histórico, tempo restante, tempo até a carga completa, estimativa da saúde
  da bateria, aviso de bateria baixa com o tempo restante, avisos quando o controle conecta ou desconecta e teste dos botões, dos analógicos e da
  vibração, com um teste de circularidade de cada analógico. Com o controle ligado pelo cabo, mostra a bateria enquanto ele
  carrega e muda a zona morta de cada analógico e gatilho e o turbo de cada botão. A aba **Firmware** mostra a versão do
  dongle e do controle e os patches que este programa gravou. Também funciona com o controle por Bluetooth, em que o nível vem em faixas de 10%.
- **Instalador**: instala o firmware oficial no dongle, com ou sem o patch de bateria, e no controle, com patches
  opcionais que bloqueiam o atalho do turbo ou fazem o LED mostrar o nível da bateria.

O firmware original do dongle não informa a bateria, por isso ver a bateria pelo dongle exige o patch, assim
como os avisos de conexão. O painel nunca muda o firmware do controle; só o instalador muda, quando você escolhe o controle.
Pelo cabo, o painel só muda os ajustes de zona morta e turbo, que HOME + START no controle volta aos de fábrica. O controle
não informa quais patches tem, então o painel mostra os que este programa gravou nele por último, neste computador.

## O que você precisa ter

Windows de 64 bits; foi testado no Windows 11. Não é preciso instalar mais nada.

| Para | Você precisa de |
|---|---|
| Ver a bateria pelo dongle | Dongle com o patch de bateria |
| Ver a bateria com o controle carregando pelo cabo | Um cabo USB de dados, no modo XInput. Sem patch |
| Ver a bateria por Bluetooth | Controle no modo Bluetooth (**HOME + B**), pareado como "Wireless Controller". Sem dongle nem patch |
| Testar o controle | Modo XInput, ou Bluetooth como acima |
| Mudar as zonas mortas e o turbo | Controle ligado ao PC por um cabo USB de dados, no modo XInput |
| Instalar o firmware ou o patch no dongle | Dongle, internet e permissão de administrador |
| Instalar o firmware ou os patches no controle | Controle com o firmware V70, um cabo USB de dados, internet e permissão de administrador |

**Você não precisa procurar firmware nem DLL.** O instalador baixa para você.

## Antes de começar

> [!WARNING]
> Gravar firmware pode inutilizar o dongle, e talvez não haja como recuperá-lo. Se a gravação no controle falhar, não há garantia
> de recuperar o controle sem abri-lo. Provavelmente também anula a garantia. O risco é seu.

- Só são aceitos o firmware **V16** do dongle e o **V70** do controle. Qualquer outro arquivo é recusado, e o controle só é gravado
  depois de informar V70 pelo cabo.
- Não desconecte o aparelho durante a gravação. No controle, carregue a bateria antes, use o cabo direto no computador e não mexa
  no controle até o fim.
- O programa não tem assinatura digital, então o Windows pode mostrar um aviso do SmartScreen.

## Como instalar o firmware

Extraia o zip, abra `NovaLite.exe`, vá em **Firmware** e clique em **Instalar firmware** no aparelho que quer gravar. Os
patches ficam na primeira etapa, todos desativados por padrão, com um resumo do firmware que será gravado. Se este programa já
gravou a mesma escolha, ele avisa. Só a etapa de gravação pede permissão de administrador.

### O controle

O instalador grava o V70 oficial, sozinho ou com estes patches:

- **Bloquear o atalho do turbo**: M + botão e M duas vezes não mudam mais o turbo. O turbo continua na aba **Controle** do
  painel, pelo cabo.
- **LED**, em um de dois modos. **Alertas em degraus**: o LED fica na cor do modo e pisca duas vezes uma única vez com 50% de
  bateria, depois a cada 5 min a partir de 25% e a cada 90 s a partir de 10%. **Cor pela bateria**: a cor do LED mostra o nível
  no lugar da cor do modo e muda aos poucos: verde com a bateria cheia, amarelo perto da metade e vermelho no fim. Com 10% ou
  menos, pisca duas vezes a cada 90 s. Nos dois modos, o nível que o LED mostra só desce durante a descarga e volta a subir
  depois de carregar, então o LED não fica oscilando quando a leitura varia.

Os patches não mudam o desligamento que protege a bateria vazia. HOME + START não os desfaz; instalar o firmware de novo, sim.

1. Ligue o controle e conecte-o pelo cabo, direto numa porta USB, sem hub. O instalador confere se ele informa V70.
2. Quando o instalador pedir o modo de atualização, desligue o controle e desconecte o cabo. Segure **M + B + X** (o M fica abaixo
   do direcional) e conecte o cabo de novo; solte quando a luz apagar. O atalho só vale nos primeiros 5 segundos depois de o
   controle ligar, então ele precisa estar desligado de fato.
3. Se o Windows oferecer para formatar um disco chamado "UBOOT", clique em **Cancelar**.
4. No fim, o controle reinicia sozinho. O controle não informa quais patches tem: a aba **Firmware** mostra os que este
   programa gravou. Para conferir o patch do turbo, aperte M + um botão e veja que o turbo não muda.

### Arquivos da GameSir

O firmware e a ferramenta de gravação (`jl_firmware_upgrade_x64.dll`) são da GameSir e da JieLi, por isso não estão no zip. O instalador
baixa os dois dos endereços que estão na [página de atualização da GameSir](https://shop.gamesir.com/pages/nova-lite-dongle-and-controller-manual-firmware-update-tutorial)
e só aceita exatamente os arquivos que conhece.

Sem internet, baixe em outro computador:

1. [O firmware oficial V16 do dongle](https://cdn.shopify.com/s/files/1/2241/8433/files/T4N_dog_V16_update_2025-07-16.ufw)
   ou [o firmware oficial V70 do controle](https://cdn.shopify.com/s/files/1/2241/8433/files/T4N_lite_V70_2025-07-16.ufw),
   um arquivo `.ufw`. Na primeira etapa, escolha **Arquivo do meu computador**.
2. [O atualizador manual da GameSir](https://doc.xiaoji.com/ueditor/php/upload/file/20231208/1702035432333431.zip) (35 MB), que contém a DLL. Extraia. Quando o download da ferramenta falhar, clique em
   **Escolher pasta…** e selecione a pasta extraída.

## Como desinstalar

Desative **Iniciar com o Windows** nos ajustes, saia pelo ícone perto do relógio e apague a pasta do programa. Os dados ficam em
`%LOCALAPPDATA%\NovaLitePainel` e `%LOCALAPPDATA%\NovaLiteInstalador`.

Para tirar os patches, instale o firmware de novo com eles desativados.

## Proteções

- O instalador só grava arquivos com SHA-256 conhecido: o V16 ou o V70 oficial, ou uma das versões deles com patch, cada uma só
  no próprio aparelho.
- Ele para se encontrar um aparelho diferente do escolhido, mais de um aparelho ou um arquivo que não corresponde ao aparelho.
- O painel só envia três consultas de leitura ao dongle e, durante o teste, a vibração. Para distinguir o dongle do controle ligado pelo cabo, que o Windows vê como iguais, ele antes manda a cada um uma consulta de leitura. Pelo cabo, o controle recebe consultas de leitura da bateria, dos ajustes e, na aba **Firmware**, da versão; os ajustes só são gravados ou salvos quando você clica em **Aplicar**, **Desfazer** ou **Salvar**. As leituras da bateria ficam no seu computador.
- Só usa a internet para baixar esses arquivos e, quando você clica em **Procurar atualizações**, para consultar a versão mais recente no GitHub.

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
