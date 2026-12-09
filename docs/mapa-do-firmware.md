# Mapa do firmware

[English version](firmware-map.md)

Esta página mostra como os dois firmwares são organizados, para quem quiser lê-los com os nomes da pasta [`symbols/`](../symbols). Tudo
aqui vem da leitura do código do dongle V16 e do controle V70.

## O caminho de um botão

```mermaid
flowchart TB
    subgraph C["Controle"]
        A["Botões, analógicos e gatilhos"] --> B["Estado de 28 bytes"]
    end
    subgraph D["Dongle"]
        E["Cópia do estado"] --> F["Relatório para o modo USB atual"]
    end
    B -->|"Bluetooth LE"| E
    F -->|"Switch, XInput ou DInput"| G["PC"]
```

1. O controle varre uma grade de 3 por 5 botões, mais quatro ligados direto ao chip. Os analógicos e os gatilhos passam por filtro e
   calibração.
2. Tudo é reunido em 28 bytes e enviado em uma [mensagem do fabricante](protocol.md) (em inglês).
3. O dongle recebe a mensagem, guarda uma cópia do estado e volta ao laço principal. O relatório USB é montado a partir dessa cópia, e não
   no momento em que a mensagem chega.
4. O relatório depende do modo. Para o PC, o dongle pode ser um controle de Switch, XInput ou DInput.

O estado não tem um campo para a bateria e, no modo Switch, o dongle preenche o byte de bateria do relatório com um valor fixo.

## O que ocupa espaço

| Área | Controle | Dongle |
|---|---:|---:|
| Rádio e Bluetooth | 46% | 46% |
| Sistema operacional, energia, memória e outras funções básicas | 22% | 35% |
| Leitura dos comandos e montagem dos relatórios | 9% | 9% |
| Áudio | 10% | 0% |
| Atualização do firmware | 6% | 6% |
| USB | 4% | 5% |
| Criptografia | 3% | na ROM |

São fatias do código, sem contar as ROMs, e a divisão é aproximada. No controle, o áudio ocupa mais espaço que os botões e os analógicos,
com código de microfone e de cancelamento de eco.

## Tarefas

Os dois rodam um pequeno sistema operacional de tempo real, e as tabelas de tarefas têm os mesmos nomes e prioridades. Estas são as mais
importantes:

| Tarefa | Prioridade | Trabalho |
|---|---:|---|
| `zikway_task` | 2 | O produto em si: comandos, relatórios, vibração, bateria e configurações |
| `btstack` | 2 | Protocolos Bluetooth |
| `btctrler` | 4 | Controle do rádio Bluetooth |
| `sys_event`, `systimer` | 7 | Eventos e temporizadores do sistema |
| `app_core` | 1 | Inicialização e mensagens do aplicativo |

## Bateria

No máximo a cada 400 milissegundos, o controle mede a tensão e guarda a porcentagem. Fora do carregador, ele avisa que a
bateria está fraca abaixo de uns 3,5 V, e abaixo de 3,3 V o nível vira zero.

Um pedido de bateria só lê o valor guardado. Conectado direto ao PC por Bluetooth (HOME + B), o controle imita um DualShock 4 e envia o
nível junto com os botões, em faixas de 10%. O código também tem o serviço de bateria padrão do Bluetooth, que ainda não foi testado.

## Por onde começar a ler

| Assunto | Controle | Dongle |
|---|---|---|
| Laço principal | `zikway_task` (`0x01E3BE36`) | `app_main_task` (`0x01E04F8C`) |
| Inicialização | `ctrl_entry` (`0x01E00120`) | `app_entry` (`0x01E00120`) |
| Leitura dos botões | `gamepad_scan_inputs_build_cmd02_state` (`0x01E37782`) | |
| Calibração dos analógicos | `gamepad_analog_calibration_state_machine` (`0x01E38A3E`) | |
| Porcentagem da bateria | `battery_mv_to_percent_linear` (`0x01E39458`) | |
| Estado do controle | `a5_gamepad_state_to_big_endian` (`0x01E39866`) | `decode_gamepad_state_be` (`0x01E04722`) |
| Ligação entre os dois | `gamepad_bluetooth_event_bridge` (`0x01E3678A`) | `gamepad_ble_client_event_handler` (`0x01E01A3A`) |
| Modos USB | `usbd_class_init` (`0x01E34F1E`) | `usbd_class_init` (`0x01E012EC`) |

A parte menos compreendida é o rádio. As funções dele têm nome, mas o fabricante do chip não publica o que faz a maioria dos registradores.
