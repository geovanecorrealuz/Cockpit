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

ultimo_acc = -1
ultimo_brk = -1

# Variáveis dinâmicas para a auto-calibração do tamanho do pneu
raio_pneu_tras = 0.35 
raio_pneu_diant = 0.35

# === AJUSTE DE INTENSIDADE (FREIO) ===
FATOR_FORCA_BRK = 0.75  # 100% do LMU = 75% do Motor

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
            
            pit_limiter = carro_telem.mSpeedLimiter

            # ==========================================
            # --- LEITURA FÍSICA E AUTO-CALIBRAÇÃO ---
            # ==========================================
            velocidade_carro = abs(carro_telem.mLocalVel.z)
            
            rot_fl = abs(carro_telem.mWheels[0].mRotation)
            rot_fr = abs(carro_telem.mWheels[1].mRotation)
            rot_rl = abs(carro_telem.mWheels[2].mRotation)
            rot_rr = abs(carro_telem.mWheels[3].mRotation)
            
            max_rot_tras = max(rot_rl, rot_rr)
            min_rot_diant = min(rot_fl, rot_fr) # O Freio usa min() porque a roda que trava gira mais devagar

            # AUTO-CALIBRAÇÃO: Se o carro estiver rápido (ex: final de reta) e o piloto soltar os pedais, 
            # a roda não está escorregando. O script descobre o tamanho exato do pneu nesse milissegundo.
            if velocidade_carro > 20.0 and carro_telem.mUnfilteredThrottle < 0.05 and carro_telem.mUnfilteredBrake < 0.05:
                if max_rot_tras > 0:
                    raio_pneu_tras = max(0.30, min(0.40, velocidade_carro / max_rot_tras))
                if min_rot_diant > 0:
                    raio_pneu_diant = max(0.30, min(0.40, velocidade_carro / min_rot_diant))

            # ==========================================
            # --- LÓGICA DOS MOTORES (TC, ABS e DERRAPAGEM) ---
            # ==========================================
            forca_acc = 0
            forca_brk = 0

            # 1. ACELERADOR 
            tc_atuando = carro_telem.mUnfilteredThrottle - carro_telem.mFilteredThrottle
            corte_de_marcha = (carro_telem.mUnfilteredThrottle > 0.20) and (carro_telem.mFilteredThrottle < 0.05)
            
            # Com o raio exato, calculamos se a roda está girando mais rápido que o asfalto (Derrapagem Física)
            velocidade_roda_tras = max_rot_tras * raio_pneu_tras
            escorregamento_acc = velocidade_roda_tras - velocidade_carro
            
            if carro_telem.mUnfilteredThrottle > 0.10:
                # GATILHO DUPLO: O jogo tem que apontar o TC (>0.12) E a roda tem que tentar patinar no chão (>1.0)
                # Isso blinda o sistema contra os "atrasos" inofensivos do motor do jogo na reaceleração
                if pit_limiter == 0 and tc_atuando > 0.12 and not corte_de_marcha and escorregamento_acc > 1.0: 
                    forca_acc = int((tc_atuando * 150) + (escorregamento_acc * 10))
                # Derrapagem bruta no braço (escorregou mais de 2.5m/s)
                elif escorregamento_acc > 2.5:
                    forca_acc = int((escorregamento_acc - 2.5) * 15)

            # 2. FREIO (ABS e Roda Travada)
            abs_atuando = carro_telem.mUnfilteredBrake - carro_telem.mFilteredBrake
            
            velocidade_roda_diant = min_rot_diant * raio_pneu_diant
            escorregamento_brk = velocidade_carro - velocidade_roda_diant

            if abs_atuando > 0.05: 
                forca_brk = int(abs_atuando * 300)
            elif velocidade_carro > 5.0 and carro_telem.mUnfilteredBrake > 0.1: 
                if escorregamento_brk > 3.0:
                    forca_brk = int((escorregamento_brk - 3.0) * 20)

            # --- REDUTORES E RAMPAS DE FORÇA ---
            
            forca_acc_base = max(0, min(100, forca_acc))
            forca_brk_base = max(0, min(100, forca_brk))
            
            # RAMPA DINÂMICA DO ACELERADOR (Suavizada 85% para 80%)
            fator_dinamico_acc = 0.85 - (0.05 * (forca_acc_base / 100.0))
            forca_acc = int(forca_acc_base * fator_dinamico_acc)
            
            # REDUTOR FIXO DO FREIO
            forca_brk = int(forca_brk_base * FATOR_FORCA_BRK)

            # Limite final preventivo
            forca_acc = max(0, min(100, forca_acc))
            forca_brk = max(0, min(100, forca_brk))

            # --- FILTRO DE RUÍDO SERIAL ---
            if forca_acc == 0 and ultimo_acc != 0:
                if arduino: arduino.write(f"ACC:0\n".encode())
                ultimo_acc = 0
            elif abs(forca_acc - ultimo_acc) >= 3:
                if arduino: arduino.write(f"ACC:{forca_acc}\n".encode())
                ultimo_acc = forca_acc
                
            if forca_brk == 0 and ultimo_brk != 0:
                if arduino: arduino.write(f"BRK:0\n".encode())
                ultimo_brk = 0
            elif abs(forca_brk - ultimo_brk) >= 3:
                if arduino: arduino.write(f"BRK:{forca_brk}\n".encode())
                ultimo_brk = forca_brk
            # ==========================================

            
            # --- LEITURA DAS VARIÁVEIS (LEDS) ---
            game_phase = info_global.mGamePhase
            
            raw_yellow_state = info_global.mYellowFlagState
            yellow_state = int.from_bytes(raw_yellow_state, 'little', signed=True) if isinstance(raw_yellow_state, bytes) else raw_yellow_state
            
            sectors = list(info_global.mSectorFlag)
            amarela_local = (1 in sectors)
            
            in_pits_status = carro_score.mInPits 
            velocidade_carro_kmh = velocidade_carro * 3.6 
            player_flag = carro_score.mFlag
            
            # --- MÁQUINA DE ESTADOS UNIFICADA (LEDS) ---
            comando_enviar = "BLUE" 
            
            if pit_limiter == 1:
                comando_enviar = "PIT_LIMITER_ON"
            elif in_pits_status > 0 and velocidade_carro_kmh < 2.0:
                comando_enviar = "WHITE"
            elif game_phase == 7 or player_flag == 4:
                comando_enviar = "RED"
            elif game_phase == 6 or carro_score.mUnderYellow or player_flag == 3:
                comando_enviar = "YELLOW"
            elif player_flag == 6 or player_flag == 2:
                comando_enviar = "BLUE_FLAG"
            elif game_phase == 5: 
                comando_enviar = "GREEN_FLAG"
            
            # --- ENVIO PARA O ESP32 (LEDS) ---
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