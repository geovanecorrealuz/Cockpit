import time
import serial
from lmu_data import SimInfo

PORTA_COM = "COM5"
BAUD_RATE = 115200

try:
    arduino = serial.Serial(PORTA_COM, BAUD_RATE, timeout=1)
except Exception as e:
    arduino = None

ultima_flag = None

try:
    info = SimInfo()
except Exception as e:
    exit()

try:
    while True:
        if info.LMUData.telemetry.playerHasVehicle:
            player_idx = info.LMUData.telemetry.playerVehicleIdx
            carro_telem = info.LMUData.telemetry.telemInfo[player_idx]
            info_global = info.LMUData.scoring.scoringInfo
            carro_score = info.LMUData.scoring.vehScoringInfo[player_idx]
            
            # --- LEITURA DAS VARIÁVEIS ---
            pit_limiter = carro_telem.mSpeedLimiter
            game_phase = info_global.mGamePhase
            
            raw_yellow_state = info_global.mYellowFlagState
            yellow_state = int.from_bytes(raw_yellow_state, 'little', signed=True) if isinstance(raw_yellow_state, bytes) else raw_yellow_state
            
            sectors = list(info_global.mSectorFlag)
            amarela_local = (1 in sectors)
            
            in_pits_status = carro_score.mInPits 
            velocidade_carro = abs(carro_telem.mLocalVel.z) * 3.6 
            player_flag = carro_score.mFlag
            
            # --- MÁQUINA DE ESTADOS UNIFICADA ---
            comando_enviar = "BLUE" # Fundo padrão (corrida limpa)
            
            # 1. Pit Limiter (Prioridade Máxima)
            if pit_limiter == 1:
                comando_enviar = "PIT_LIMITER_ON"
                
            # 2. Carro no Box/Garagem Parado (Branco)
            elif in_pits_status > 0 and velocidade_carro < 2.0:
                comando_enviar = "WHITE"
                
            # 3. Bandeira Vermelha
            elif game_phase == 7 or player_flag == 4:
                comando_enviar = "RED"
                
            # 4. Bandeira Amarela
            elif game_phase == 6 or carro_score.mUnderYellow or player_flag == 3:
		#Os comandos abaixo foram comentados pois estavam gerando muita mudanca desnecessaria de estado
		#or yellow_state in [1, 2, 3, 4, 5, 6] 
		#or amarela_local 
                comando_enviar = "YELLOW"
                
            # 5. Bandeira Azul
            elif player_flag == 6 or player_flag == 2:
                comando_enviar = "BLUE_FLAG"
                
            # 6. Bandeira Verde
            elif game_phase == 5: 
		#Os comandos abaixo foram comentados pois estavam gerando muita mudanca desnecessaria de estado
		#or player_flag == 1:
                comando_enviar = "GREEN_FLAG"
            
            # --- ENVIO PARA O ESP32 ---
            if ultima_flag == "PIT_LIMITER_ON" and comando_enviar != "PIT_LIMITER_ON":
                if arduino: arduino.write(b'PIT_OFF\n')
                time.sleep(0.1) 
                
            if comando_enviar != ultima_flag:
                ultima_flag = comando_enviar
                if arduino: 
                    arduino.write(f"{comando_enviar}\n".encode())

        time.sleep(0.05)

except KeyboardInterrupt:
    info.close()
    if arduino and arduino.is_open:
        arduino.close()