#include <Arduino.h>
#include <IRremoteESP8266.h>
#include <IRsend.h>

// Pino GPIO 2 conectado ao resistor
const uint16_t kIrLedPin = 25;
IRsend irsend(kIrLedPin);

// Codigos IR - Padrao NEC (32 bits)
#define HEX_LIGA     0xF7C03F
#define HEX_DESLIGA  0xF740BF
#define HEX_BRANCO   0xF7E01F
#define HEX_VERMELHO 0xF720DF
#define HEX_VERDE    0xF7A05F
#define HEX_AMARELO  0xFF38C7
#define HEX_AZUL     0xF7609F

String estadoAtual = "WHITE"; // Já inicia como WHITE
String estadoAnterior = "WHITE";
String estadoAntepassado = "WHITE";

unsigned long ultimoTempoPisca = 0;
unsigned long ultimoReforcoBranco = 0; // Temporizador para o reforço caso a fita seja ligada depois
bool comandoVerdeEnviado = false;
bool estadoLedPisca = false;

void sendIRCommand(uint32_t code) {
  irsend.sendNEC(code, 32);
}

void setup() {
  Serial.begin(115200);
  irsend.begin();
  delay(500);
  
  // Reforço inicial: assim que o ESP liga, já manda o branco
  sendIRCommand(HEX_BRANCO);
  ultimoReforcoBranco = millis();

  Serial.println("ESP32_LEDS_COCKPIT_READY"); // Sinal de identificação para o Python
}

void loop() {
  // 1. Escuta comandos do Python
  if (Serial.available() > 0) {
    String comando = Serial.readStringUntil('\n');
    comando.trim();

    // Resposta para a busca automática do Python
    if (comando == "IDENTIFY") {
      Serial.println("ESP32_LEDS_COCKPIT_READY");
      return;
    }

    if (comando != "") {
      estadoAtual = comando;
      
      if (estadoAtual == "ON") { sendIRCommand(HEX_LIGA); }
      else if (estadoAtual == "OFF") { sendIRCommand(HEX_DESLIGA); }
      else if (estadoAtual == "RED") { sendIRCommand(HEX_VERMELHO); }
      else if (estadoAtual == "GREEN") { sendIRCommand(HEX_VERDE); }
      else if (estadoAtual == "YELLOW") { sendIRCommand(HEX_AMARELO); }
      else if (estadoAtual == "BLUE") { sendIRCommand(HEX_AZUL); }
      else if (estadoAtual == "WHITE") { 
        sendIRCommand(HEX_BRANCO); 
        ultimoReforcoBranco = millis(); // Reseta se o Python mandar branco (ex: carro no box)
      }
    }
  }

  // REFORÇO SEGURO: Se estiver em WHITE (ocioso/garagem), reenvia o sinal a cada 10 segundos 
  // caso a fita de LED seja ligada na tomada depois do ESP.
  if (estadoAtual == "WHITE") {
    if (millis() - ultimoReforcoBranco >= 10000) {
      sendIRCommand(HEX_BRANCO);
      ultimoReforcoBranco = millis();
    }
  }

  if (estadoAtual != "PIT_LIMITER_ON" && estadoAtual != "BLUE_FLAG") {
    sendIRCommand(HEX_LIGA);
  }

 // 6. Lógica da bandeira verde (5s ligada e depois vai pra azul)
  if (estadoAtual == "GREEN_FLAG" or (estadoAntepassado == "PIT_LIMITER_ON" && estadoAnterior == "GREEN_FLAG")) {
    Serial.println("Logica da bandeira verde");
    Serial.print("estadoAntepassado | "); 
    Serial.println(estadoAntepassado);
    Serial.print("estadoAnterior | "); 
    Serial.println(estadoAnterior);
    Serial.print("estadoAtual | ");
    Serial.println(estadoAtual);
    Serial.println("----------");

    if (comandoVerdeEnviado == false) {
      sendIRCommand(HEX_VERDE);    
      ultimoTempoPisca = millis();   
      comandoVerdeEnviado = true;    
    }

    if (millis() - ultimoTempoPisca >= 5000) {
      sendIRCommand(HEX_AZUL);
      estadoAtual = "BLUE";
      comandoVerdeEnviado = false; 
    } 
  } 
  else {
    comandoVerdeEnviado = false;
  }

  estadoAntepassado = estadoAnterior;
  estadoAnterior = estadoAtual;

  // 2. Lógica do Pisca-Pisca da Bandeira Azul (1s LIGADO / 0,5s DESLIGADO)
  if (estadoAtual == "BLUE_FLAG") {
    unsigned long tempoAtual = millis();
    sendIRCommand(HEX_AZUL);

    if (estadoLedPisca && (tempoAtual - ultimoTempoPisca >= 1000)) {
      sendIRCommand(HEX_DESLIGA); // Desliga após 2 segundos
      estadoLedPisca = false;
      ultimoTempoPisca = tempoAtual;
    } 
    else if (!estadoLedPisca && (tempoAtual - ultimoTempoPisca >= 500)) {
      sendIRCommand(HEX_LIGA); // Liga em azul após 1 segundo
      estadoLedPisca = true;
      ultimoTempoPisca = tempoAtual;
    }
  }
 
  // 3. Lógica do Pisca-Pisca do limitador do pit (1s LIGADO / 0,5s DESLIGADO)
  if (estadoAtual == "PIT_LIMITER_ON") {
    unsigned long tempoAtual = millis();
    sendIRCommand(HEX_VERMELHO);

    if (estadoLedPisca && (tempoAtual - ultimoTempoPisca >= 1000)) {
      sendIRCommand(HEX_DESLIGA); // Desliga após 2 segundos
      estadoLedPisca = false;
      ultimoTempoPisca = tempoAtual;
    } 
    else if (!estadoLedPisca && (tempoAtual - ultimoTempoPisca >= 500)) {
      sendIRCommand(HEX_LIGA); // Liga em azul após 1 segundo
      estadoLedPisca = true;
      ultimoTempoPisca = tempoAtual;
    }
  }

  // 4. Lógica do Pisca-Pisca do limitador do pit (1s LIGADO / 0,5s DESLIGADO)
  if (estadoAtual == "PIT_LIMITER_OFF") {
    sendIRCommand(HEX_LIGA); // Garante que estará ligado depois de sair de desligar o limitar do pit
    sendIRCommand(HEX_AZUL);
  }

  // 5 Lógica do carro fora da pista
  if (estadoAtual == "CAR_OF_TRACK") {
    sendIRCommand(HEX_BRANCO);
  }
}