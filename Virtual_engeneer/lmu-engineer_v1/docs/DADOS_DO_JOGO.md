# Dados do jogo

Fonte: memória compartilhada oficial do LMU (`LMU_Data`), lida por `race/lmu_data.py` (mesmo mecanismo do Cockpit Pulse). `Tracker` consulta a 2 Hz, só campos necessários; com o jogo fechado, olha a cada 5 s sem criar nada.

## Campos usados
- **Scoring:** `mTrackName`, `mSession`, `mEndET`, `mCurrentET`, `mMaxLaps`, `mLapDist` (comprimento da pista), `mRaining`, `mAmbientTemp`, `mTrackTemp`, `mAvgPathWetness`, `mMaxPathWetness`, `mCloudCoverage`, `mTrackGripLevel`, `mTimeOfDay`, `mWind`, `mNumVehicles`.
- **Linha do veículo no scoring:** `mLapDist` (distância na volta), `mVehicleName`, `mVehicleClass`, `mNumPitstops`, `mUnderYellow`, `mInPits`, `mTotalLaps`, `mPlace`, `mTimeBehindNext`.
- **Telemetria das rodas:** `mTemperature`, `mBrakeTemp`, `mWear`, `mPressure`, `mFrontTireCompoundName`, `mRearTireCompoundName`.

## Cálculos
- Média de combustível/energia só com **voltas limpas** (sem box, amarela, limitador, reabastecimento); mínimo de 2 (`calc.MIN_SAMPLES`). Desconta a parte da volta em andamento.
- Voltas restantes: prova por tempo conta a volta da bandeirada e quando o **líder geral** cruza a linha; sem voltas limpas suas usa o ritmo do líder. Prova por voltas usa `mMaxLaps`.
- Abastecer: meia volta de reserva (`RESERVE_LAPS`), arredonda para cima, avisa se não cabe num tanque.
- Desgaste: o sentido do número é deduzido pela variação desde o pneu novo do stint; é aproximação.
- Clima: o jogo não entrega previsão; o app mede tendência desde que abriu.

## Cobertura (`clair.COVERAGE`)
Lista de dados e a regra de "veio ou não": tipo de sessão, pista e carro, tempo restante, distância na volta, combustível, consumo, posição, gaps, tempos de volta, temperatura dos pneus e ideal, freios, desgaste, pressão, composto, chuva, umidade, temperaturas, vento. Alimenta "o que está faltando", o botão *Ver dados lidos* (`dados_jogo.json`) e o log quando a Clair diz "ainda não consigo".

## Não verificado
Unidade de `mTimeOfDay`; sentido de `mWear`; se `mEndET` é a duração total; nome do processo do LMU. Para completar a leitura, peça ao dono um `dados_jogo.json` tirado dentro do carro.
