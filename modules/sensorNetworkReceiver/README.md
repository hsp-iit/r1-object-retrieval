# sensorNetworkReceiver

Module used to receive messages on a RPC Port coming from an external Sensor Network and forward them to another BufferedPort.
The module then waits to receive from another port what is the reply to the RPC command.

Used to manage input commands from PAVIS sensor network and interface them with the ports of the r1Obr-orchestrator module

## Ports
| Port | Default | Content |
|------|---------|---------|
| RPC server (`rpc_port`) | `/sensorNetworkReceiver/rpc` | the commands of the sensor network; `help` describes the module |
| output (`output_port`) | `/sensorNetworkReceiver/output:o` | each command received, forwarded as a string |
| input (`input_port`) | `/sensorNetworkReceiver/input:i` | the reply to the command, returned to the RPC client |

If no reply arrives within five minutes, the RPC client gets `nack`.

## LLM intent detection
With `llm_active true`, every command is first sent to an LLM (an `LLM_nwc_yarp` client: `llm_local`, default
`/sensorNetworkReceiver/llm/rpc`, connected to `llm_remote`, default `/yarpgpt/rpc`), with the system prompt
`llm_prompt`. Depending on the answer of the LLM, the module calls the r1Obr-orchestrator directly, through the
[r1OrchestratorRPC](../../interfaces/r1OrchestratorRPC) client `/sensorNetworkReceiver/r1Orchestrator/thrift:c`:
- `say <sentence>`: the robot says the sentence, and the RPC client gets `Ok` at once;
- `go <location>`: `go`, the robot goes to the location;
- `search <object> [<location>]`: `searchObject` (or `searchObjectLocation`).

Any other answer: the command is forwarded to the output port as without the LLM.


