# O controle que não mostrava a bateria

[English version](case-study.md)

O GameSir Nova Lite se conecta ao PC por um dongle USB, e nesse modo o Windows não sabe quanta bateria resta. Ele vê um controle ligado
no cabo e sempre cheio.

O controle mede a própria bateria. A informação se perdia em algum ponto entre ele e o PC, dentro do firmware dos dois aparelhos, que não
tem documentação pública.

A GameSir publica atualizações para os dois. Os arquivos são cifrados, mas a comunidade já tinha estudado a cifra da JieLi, fabricante dos
chips, e a chave pôde ser recuperada dos próprios arquivos. Para não tomar lixo por código, bastou conferir as somas de verificação do
programa, e todas bateram.

## Uma noite, dois patches

Na noite de 3 de dezembro de 2026, o firmware já estava decifrado, mas longe de ser legível. Os textos que ele contém e um desmontador
simples, escrito naquela mesma noite, bastaram para achar a causa.

O controle e o dongle trocam [mensagens curtas](protocol.md), cada uma com um número de comando. O `0x04` pede a bateria, e o controle
sabe responder. Só que o dongle nunca pergunta. E, quando o PC pergunta, o dongle responde por conta própria que não conhece o comando,
sem consultar o controle.

A correção parecia simples. Bastava o dongle repassar a pergunta para um lado e a resposta para o outro. Antes de gravar qualquer coisa,
impus uma condição: tinha que dar para voltar atrás. Por isso o patch não mexe na parte do dongle que recebe atualizações, para que o
arquivo original da GameSir pudesse ser gravado de novo. Ainda havia um risco, porque o programa alterado é o mesmo que percebe o botão de
atualização.

O código novo entrou no lugar de um trecho que o programa nunca executa. Foram 22 bytes alterados, gravados com o atualizador da GameSir,
que tem os botões em chinês. O dongle voltou a funcionar e o controle conectou, mas a bateria não apareceu.

A vibração deu uma pista. Ela também vai do dongle para o controle e continuava funcionando, então o controle estava recebendo mensagens.
Uma versão de diagnóstico confirmou que a pergunta sobre a bateria saía do dongle. Faltava investigar o caminho de volta.

O dongle fala com o PC por mais de um canal. Um leva os botões e os analógicos, outro leva os comandos do fabricante, e uma variável diz
qual usar. Ela ainda guardava o valor deixado pelos botões, e a resposta da bateria saía pelo canal errado.

O segundo patch escolhe o canal certo antes de responder. Com ele veio a primeira leitura:

```text
A5 06 04 3B 00 EA
```

O `3B` é 59 em hexadecimal. O controle estava com 59% de bateria, e o PC finalmente sabia disso, menos de duas horas depois do começo da
busca. Os botões, a vibração e a reconexão continuaram como antes.

## Já não era só sobre a bateria

Resolver a bateria exigiu ler só um pedaço do firmware. No dia seguinte começou a leitura do resto.

O [Ghidra](https://github.com/NationalSecurityAgency/ghidra) transforma código de máquina em algo próximo de C, desde que conheça o
processador. Para os chips da JieLi, ele depende de um [módulo da comunidade](https://github.com/aleph-void/AV-Ghidra-SLEIGH-JieLi-PI32).
Com esse módulo, encontrou 185 funções no dongle, muito menos do que deveria haver.

O chip usa só 25 bits do endereço de uma chamada e descarta o resto. O módulo não descartava, e as chamadas a funções na memória interna do
chip iam parar em endereços que não existem. Com essa linha corrigida, o Ghidra passou a encontrar 826 funções.

No controle, o problema era outro. Algumas funções não terminavam e se emendavam na seguinte, porque o módulo não reconhecia uma das
formas da instrução de retorno.

As principais correções estão [em uma lista](../ghidra/README.md#what-the-module-fixes-change) (em inglês). Com elas e com os scripts de
análise, os dois firmwares foram decompilados por inteiro, sem falhas.

## O pedaço que não estava nos arquivos

Ainda faltava uma parte. O chip sai de fábrica com um programa gravado dentro dele, a ROM, que nenhuma atualização traz. O firmware chama
funções da ROM o tempo todo, mas nos arquivos só aparecem os endereços delas.

Esses chips têm um modo de atualização que aceita comandos pela USB, e a comunidade já tinha
[documentado](https://github.com/kagaimiq/jl-uboot-tool) boa parte deles. Um dos comandos lê a memória. Quando foi apontado para a ROM do
dongle, o chip travou.

Na memória comum, o mesmo comando funcionava. A saída foi levar a ROM até lá, com um programa de 26 bytes que copiava um trecho de cada vez
para onde o comando conseguia ler. Nove minutos depois da primeira falha, os 28 KB estavam no PC. O programa ficava só na memória
temporária, que se apaga quando o dongle é desconectado.

A confirmação veio do programa de inicialização do dongle, que nunca tinha sido aberto por inteiro. Ele é compactado com a ROM como
referência e, sem ela, faltavam 1.668 dos seus 6.156 bytes. Com ela, não faltou nenhum.

No controle, foi preciso um passo a mais. Como ele tem bateria, desconectar o cabo não o tira do modo de atualização, e um segundo programa
teve que reiniciá-lo no final.

## Dar nome a 4.025 funções

O código decompilado vem sem nomes. A função que calcula a porcentagem da bateria, por exemplo, aparece como `FUN_01e39458`, e havia 4.025
funções para identificar.

Algumas foram reconhecidas pelas mensagens de log que ficaram no firmware. Muitas outras vieram do SDK público da JieLi. Ao comparar textos
e chamadas, dava para saber quais trechos eram bibliotecas do fabricante. O resto saiu da leitura do código, função por função, com apoio
de IA.

Um nome errado atrapalha mais do que nome nenhum, porque engana quem lê depois. Por isso cada proposta trazia a evidência e um grau de
confiança, um script recusava as que não batiam com o código, e as mais fracas ficaram de fora. Os scripts também precisaram de
conferência. Um deles apagava parâmetros sem avisar, e isso só apareceu quando as funções foram comparadas antes e depois.

A diferença aparece em um trecho do controle. No começo, o Ghidra o mostrava assim:

```c
uVar1 = Ram001e5044;
if (((uVar1 & 0x40) == 0) && ((bRam000063d8 & 1) != 0)) {
  bRam000063d8 = 0;
  FUN_01e22b7a(&UNK_01e50a64,0);
  FUN_01e358ba(2);
}
return uVar3;
```

Depois das correções e dos nomes, ele ficou assim:

```c
portb_input = JL_PORTB.IN;
if (((portb_input & 0x40) == 0) && ((g_usb_battery_connection_flags & 1) != 0)) {
  g_usb_battery_connection_flags = 0;
  ctrl_log_printf("on_battery_evt=%d",0);
  gamepad_set_application_state(2);
}
return battery_event;
```

Agora dá para entender o que ele faz. `JL_PORTB.IN` lê os pinos do chip, e um deles indica se o cabo está conectado. Se o controle estava
ligado a um PC e o cabo sai, ele anota isso no log e desliga.

## O que o código diz sobre o controle

A leitura também mostrou como o próprio aparelho funciona.

Para quem joga, o mais importante é a velocidade. Pelo dongle, o controle envia seu estado 125 vezes por segundo, contra mil pelo cabo. As
[medições do Gamepadla](https://gamepadla.com/gamesir-nova-lite.html), feitas com um firmware anterior, ficam perto disso: cerca de 120 e 940.

Também não há sensor de movimento, e a GameSir [não anuncia nenhum](https://gamesir.com/support/manuals/gamesir-nova-lite). Mesmo assim, o protocolo
reserva espaço para acelerômetro e giroscópio. Esses campos levam sempre os mesmos valores, como se o controle estivesse parado sobre uma
mesa.

Já o modo Bluetooth está no manual, com o nome "DS4", do controle do PlayStation 4. O código mostrou até onde vai a imitação: com
HOME + B, o controle usa a identificação da própria Sony e envia os dados no formato dela. Isso foi confirmado na prática.

## Conclusão

A bateria dependia de algumas dezenas de bytes. Todo o resto veio de querer entender o que havia em volta deles.

O nível agora aparece em um ícone ao lado do relógio do Windows. O programa que o mostra está [neste repositório](../app), e outras pessoas
podem instalá-lo. As correções do Ghidra já estão aqui e podem poupar trabalho a quem abrir outro aparelho com chip da JieLi.
