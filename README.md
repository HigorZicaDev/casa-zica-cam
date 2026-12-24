# Casa Zica Cam

Gravador local, leve e contínuo para câmeras IP com RTSP em Linux (testado com iCSee A28 no Linux Mint / Ubuntu / Debian, mas compatível com qualquer câmera RTSP H.264 na rede local).

O projeto grava sua câmera 24 horas por dia diretamente no disco do servidor ou computador Linux, salvando **um arquivo `.mp4` por hora**, organizado em **pastas por data**, para você abrir e assistir direto pelo gerenciador de arquivos — **sem Docker, sem banco de dados, sem dependências pip e sem interface web**.

---

## Por que usar?

- **Pronto para qualquer ambiente:** detecta automaticamente seu usuário Linux, pasta de vídeos (`~/Vídeos` ou `~/Videos`), fuso horário e aceita qualquer câmera IP na rede local (`192.168.x.x`, `10.x.x.x` ou `172.16-31.x.x`).
- **Leve no processador:** copia o vídeo H.264 original da câmera sem recodificar (converte apenas o áudio para AAC para garantir compatibilidade com qualquer player).
- **Arquivos fáceis de navegar:** pastas por dia (`AAAA-MM-DD`) com vídeos por hora (`HH-MM-SS.mp4`).
- **Auto-gerenciado:** apaga gravações antigas automaticamente (retenção de 24 h), respeita limite de espaço em disco e reinicia sozinho se a rede ou a câmera cair.
- **Seguro por padrão:** não abre portas de rede, roda com usuário Linux isolado (`systemd`) e guarda a senha da câmera em arquivo protegido (`root:root 0600`), sem nunca exibir a URL em logs ou na lista de processos.
- **Zero dependências externas:** usa apenas ferramentas nativas do Linux (`Python 3`, `FFmpeg`, `FFprobe`, `Bash` e `systemd`).

---

## Como as gravações ficam organizadas

```text
~/Vídeos/casa-zica-cam/      (ou ~/Videos/casa-zica-cam/ em sistemas em inglês)
├── 2026-12-23/
│   ├── 13-42-18.mp4
│   ├── 14-00-01.mp4
│   └── 15-00-00.mp4
└── 2026-12-24/
    └── 00-00-01.mp4
```

### Como funciona na prática

1. Enquanto a hora está em andamento, o vídeo é gravado dentro de uma pasta oculta e privada chamada `.captura/`.
2. Na virada de cada hora cheia, o FFmpeg fecha o arquivo e o gravador move o `.mp4` finalizado para a pasta do dia (usando *hard link* no mesmo disco, ou seja, instantaneamente e sem copiar os dados).
3. **É normal a pasta do dia parecer vazia na primeira hora:** o primeiro vídeo aparece assim que o primeiro trecho termina (na virada da hora ou se o serviço for reiniciado).
4. O nome do arquivo marca o horário real em que o trecho começou. Como o corte espera um quadro-chave (*keyframe*) do vídeo, pode haver alguns segundos de diferença em relação à hora exata. Se houver dois arquivos no mesmo segundo, o sistema adiciona `-02`, `-03`, etc.
5. Em caso de queda de energia, o trecho que estava aberto pode ser perdido. Ao reiniciar, o gravador verifica os temporários restantes em `.captura/`: os válidos são publicados normalmente e os corrompidos são isolados como `.incompleto` (e apagados após 24 h).

---

## Pré-requisitos

Em um servidor/computador Linux com `systemd`:

- Câmera IP acessível na rede local via protocolo **RTSP** (vídeo H.264 + áudio)
- `ffmpeg` (inclui `ffprobe`)
- `python3`
- `bash` e `systemd`
- Pelo menos **90 GB livres** no disco de destino (margem de segurança para 40 GB de gravações + 50 GB livres mínimos)

No Ubuntu, Debian ou Linux Mint, você pode instalar o FFmpeg e o Python 3 com:

```bash
sudo apt update && sudo apt install -y ffmpeg python3
```

---

## Passo a passo de instalação

### 1. Clone o repositório

No computador/servidor onde as gravações ficarão salvas:

```bash
git clone https://github.com/HigorZicaDev/casa-zica-cam.git
cd casa-zica-cam
```

### 2. (Opcional) Teste a câmera antes de instalar o serviço

Para confirmar se a URL RTSP da câmera está funcionando sem alterar nada no sistema:

1. Crie o arquivo `.env` a partir do modelo:
   ```bash
   cp .env.example .env
   chmod 600 .env
   ```
2. Edite `.env` e preencha `URLCAMERA` com a URL RTSP da sua câmera (ex.: `rtsp://usuario:senha@192.168.1.50:554/stream1` ou o formato específico do fabricante). Nunca envie o `.env` para o Git — ele já está no `.gitignore`.
3. Execute um teste real de gravação de **2 minutos**:
   ```bash
   python3 -I src/gravador.py test
   ```
   O vídeo de teste será salvo em `~/camera-recordings/test/`. Reproduza o arquivo para conferir imagem e áudio antes de seguir. (Se deixar `URLCAMERA` vazio, o script pedirá a URL de forma oculta no terminal.)

### 3. Verifique se o ambiente está pronto

Este comando **não altera nada** no sistema — apenas confere dependências, espaço em disco, caminhos e permissões:

```bash
sudo bash scripts/instalar.sh --verificar
```

### 4. Instale e inicie o serviço

Se a verificação acima foi aprovada, execute:

```bash
sudo bash scripts/instalar.sh --aplicar
```

Se quiser personalizar usuário, pasta de gravações ou fuso horário, basta passar as opções ao instalador (também funcionam com `--verificar`):

```bash
sudo bash scripts/instalar.sh --aplicar \
  --usuario=seu_usuario \
  --dir=/caminho/para/gravacoes \
  --tz=America/Sao_Paulo
```

O que o instalador faz automaticamente (e pode ser rodado novamente para atualizar o código):

1. Pede a URL RTSP de forma oculta (ou lê do `.env` se existir) e salva em `/etc/casa-zica-cam.url` com permissão restrita `root:root 0600`.
2. Cria a conta de sistema isolada `casa-zica-cam` (sem login) e adiciona seu usuário ao grupo leitor `casa-zica-cam`.
3. Instala o gravador em `/usr/local/libexec/casa-zica-cam/gravador.py`, grava as configurações não sensíveis em `/etc/casa-zica-cam.conf` e instala o serviço em `/etc/systemd/system/casa-zica-cam.service`.
4. Prepara a pasta de gravações com permissões seguras (`0750`).
5. Inicia o serviço e aguarda até 90 segundos para confirmar que o arquivo de vídeo está crescendo de verdade.

### 5. Ative a inicialização automática no boot

Para que o gravador volte a funcionar automaticamente se o servidor reiniciar:

```bash
sudo systemctl enable --now casa-zica-cam
```

---

## Como assistir às gravações

### No próprio servidor

Basta abrir a pasta de gravações pelo gerenciador de arquivos ou terminal.

> **Importante:** na primeira vez após instalar, faça logout e login novamente (ou abra uma nova sessão) para que o seu usuário passe a reconhecer o novo grupo `casa-zica-cam`.

### De outro computador na rede local (via SFTP)

No gerenciador de arquivos do Linux (Nautilus, Nemo, Dolphin, etc.), pressione `Ctrl+L` e digite:

```text
sftp://<SEU_USUARIO>@<IP_DO_SERVIDOR>/home/<SEU_USUARIO>/Vídeos/casa-zica-cam/
```

*(Ajuste para `Videos` ou o diretório personalizado que você escolheu com `--dir`.)*

O seu usuário tem permissão para **listar, assistir e copiar** os vídeos, mas **não pode apagá-los por acidente** pela pasta compartilhada.

- Nunca use `chmod 777` na pasta de gravações.
- Se precisar guardar algum trecho importante por mais de 24 h, copie o `.mp4` para fora da pasta gerenciada.

---

## Comandos do dia a dia

> **Importante:** todos os comandos que usam `scripts/...` (`status.sh`, `limpar-videos.sh`, `instalar.sh` e `validar.sh`) devem ser executados **de dentro da pasta onde você clonou o repositório** (por exemplo, `cd ~/casa-zica-cam`). Se rodar fora dela, o Linux retornará `Arquivo ou diretório inexistente`.

### Ver status da gravação

Dentro da pasta do projeto:

```bash
cd ~/casa-zica-cam   # ajuste para a pasta onde você clonou o repositório
sudo bash scripts/status.sh
```

Mostra o estado do serviço, uso de memória, diretório configurado, quantos vídeos finalizados existem, espaço ocupado/livre, o arquivo sendo gravado no momento e se há arquivos incompletos.

> **Dica de verificação:** rode `status.sh` duas vezes com 15 segundos de intervalo e confirme se o tamanho em bytes de `Em captura:` está crescendo.

### Ver os logs do serviço

```bash
sudo journalctl -u casa-zica-cam -n 30 --no-pager
```

### Parar, iniciar ou reiniciar o serviço

```bash
sudo systemctl stop casa-zica-cam
sudo systemctl start casa-zica-cam
sudo systemctl restart casa-zica-cam
```

### Apagar manualmente vídeos de uma data específica

Execute **dentro da pasta do repositório** (`cd ~/casa-zica-cam`).

Para visualizar o que seria apagado **sem excluir nada** (modo simulação):

```bash
cd ~/casa-zica-cam   # ajuste para a pasta onde você clonou o repositório
sudo bash scripts/limpar-videos.sh --data=24/12/2026 --dry-run
```

Para apagar todos os `.mp4` daquela data (sem mexer em `.captura/` nem em outras datas):

```bash
sudo bash scripts/limpar-videos.sh --data=24/12/2026
```

O script lê automaticamente o diretório configurado em `/etc/casa-zica-cam.conf`. Você também pode informar outro diretório com `--dir=/caminho/da/pasta` (ou variável `CASA_ZICA_CAM_DIR`) e usar `--quiet` para futura automação via `cron` ou `systemd timer`.

---

## Retenção automática e proteção de disco

O gravador cuida do espaço em disco sozinho:

- **Retenção de 24 horas:** a cada 5 minutos (e ao iniciar), arquivos finalizados com mais de 24 h desde a última escrita são removidos automaticamente, junto com pastas vazias.
- **Limite de 40 GB:** se o total gravado atingir 40 GB, o serviço encerra o trecho atual e, ao reiniciar, apaga os arquivos mais antigos até voltar para cerca de 39 GB (mesmo que tenham menos de 24 h).
- **Margem de 50 GB livres no disco:** se o espaço livre da partição cair para 50 GB ou menos, o gravador pausa e reavalia periodicamente para nunca encher o disco do servidor.
- **Reconexão automática:** se a câmera travar ou perder conexão (timeout RTSP de 15 s ou sem crescimento do arquivo por 120 s), o processo encerra e o `systemd` tenta reconectar após 15 s.

> Não salve arquivos pessoais dentro da pasta gerenciada de gravações.

---

## Segurança e privacidade

Este projeto foi desenhado para rodar **100% na sua rede local**:

- **Sem portas abertas:** o serviço não expõe servidor web nem API; ele apenas conecta na câmera via RTSP de saída.
- **Validação rígida de URL:** aceita apenas `rtsp://` apontando para IPs de rede local (RFC 1918: `192.168.x.x`, `10.x.x.x` e `172.16.0.0/12`), bloqueando IPs públicos, loopback (`127.0.0.1`), link-local e qualquer tentativa de injeção de comandos no `ffconcat`.
- **Credencial protegida:** a URL com usuário e senha da câmera fica em `/etc/casa-zica-cam.url` (`root:root 0600`), injetada via `systemd LoadCredential` e enviada ao FFmpeg por *stdin* (`pipe:0`), sem aparecer em `ps`, logs ou argumentos de linha de comando.
- **Isolamento do sistema:** a unidade `systemd` usa conta sem login, `ProtectSystem=strict`, `ProtectHome=tmpfs`, `NoNewPrivileges=yes`, `PrivateTmp=yes`, `MemoryMax=1G` e libera escrita apenas na pasta de gravações.
- **Proteção contra symlinks:** tanto o gravador quanto o script de limpeza ignoram ou bloqueiam links simbólicos para evitar exclusão ou sobrescrita fora da pasta esperada.

### Boas práticas recomendadas na sua rede

- **Nunca exponha** a porta RTSP (`554`) da câmera nem o SSH do servidor diretamente na internet (não faça *port forwarding* no roteador).
- Se quiser acessar de fora de casa, use uma VPN privada (ex.: WireGuard ou Tailscale).
- Se a sua câmera permitir, bloqueie o acesso dela à internet no roteador (deixando acesso apenas à rede local).

---

## Componentes instalados no sistema

| Componente | Caminho |
|---|---|
| Código do gravador | `/usr/local/libexec/casa-zica-cam/gravador.py` |
| Unidade systemd | `/etc/systemd/system/casa-zica-cam.service` |
| Configuração (diretório e usuário, sem segredos) | `/etc/casa-zica-cam.conf` |
| Credencial RTSP (`root:root 0600`) | `/etc/casa-zica-cam.url` |
| Gravações | Diretório escolhido (padrão: `~/Vídeos/casa-zica-cam/` ou `~/Videos/casa-zica-cam/`) |

---

## Estrutura do repositório e testes locais

```text
casa-zica-cam/
├── .env.example                  # Modelo para testes locais (nunca versionar .env)
├── LICENSE                       # Licença MIT
├── README.md
├── scripts/
│   ├── instalar.sh               # Verifica ambiente, instala e atualiza o serviço
│   ├── limpar-videos.sh          # Limpeza manual de vídeos por data (com --dry-run)
│   ├── status.sh                 # Consulta rápida de status e uso de disco
│   └── validar.sh                # Validação completa e testes locais
├── src/
│   └── gravador.py               # Supervisor de gravação, publicação e retenção
├── systemd/
│   └── casa-zica-cam.service     # Modelo de unidade systemd com isolamento
└── tests/
    ├── test_gravador.py          # Testes unitários e de segmentação com vídeo sintético
    └── test_scripts.py           # Testes dos scripts shell, unidade systemd e limpeza
```

Para validar sintaxe, segurança básica do `.env` (sem imprimir segredos) e rodar toda a suíte de testes no seu computador — sem acessar a câmera nem modificar o sistema:

```bash
bash scripts/validar.sh
```

---

## Licença

Distribuído sob a licença **MIT**. Veja [LICENSE](LICENSE) para mais detalhes.

## Referências

- [FFmpeg: concat e segmentação](https://ffmpeg.org/ffmpeg-formats.html)
- [systemd: diretórios, isolamento e credenciais](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html)
- [GNOME: conectar a um servidor via SFTP](https://help.gnome.org/gnome-help/nautilus-connect.html)
