from flask import Flask, render_template, request, jsonify
import requests
import random

app = Flask(__name__)

@app.after_request
def permitir_geolocalizacion(response):
    response.headers['Permissions-Policy'] = 'geolocation=(self)'
    return response

def ajustar_a_calle_real(lat, lon):
    url = f"http://router.project-osrm.org/nearest/v1/driving/{lon},{lat}"
    try:
        res = requests.get(url, headers={'User-Agent': 'NavAutoGlobal/1.0'}, timeout=3)
        if res.status_code == 200:
            datos = res.json()
            if "waypoints" in datos and len(datos["waypoints"]) > 0:
                loc = datos["waypoints"][0]["location"]
                return [loc[1], loc[0]]
    except Exception:
        pass
    return [lat, lon]

def formatear_instrucciones(route_obj):
    instrucciones = []
    legs = route_obj.get("legs", [])
    for leg in legs:
        for step in leg.get("steps", []):
            nombre_calle = step.get("name") or "vía sin nombre"
            dist_m = round(step.get("distance", 0))
            maneuver = step.get("maneuver", {})
            tipo = maneuver.get("type", "")
            mod = maneuver.get("modifier", "")

            if tipo == "depart":
                accion = f"Inicia el recorrido por {nombre_calle}"
            elif tipo == "arrive":
                accion = "Has llegado a tu destino"
            else:
                giros = {
                    "left": "Gira a la izquierda",
                    "right": "Gira a la derecha",
                    "slight left": "Gira levemente a la izquierda",
                    "slight right": "Gira levemente a la derecha",
                    "sharp left": "Gira cerrado a la izquierda",
                    "sharp right": "Gira cerrado a la derecha",
                    "straight": "Continúa recto",
                    "uturn": "Da la vuelta en U"
                }
                verbo = giros.get(mod, "Continúa")
                accion = f"{verbo} hacia {nombre_calle}"

            if dist_m > 0 and tipo != "arrive":
                instrucciones.append(f"{accion} ({dist_m} m)")
            else:
                instrucciones.append(accion)
    return instrucciones[:8]

@app.route('/')
def home():
    return render_template('index.html')

@app.route('/api/monitorear_ruta', methods=['POST'])
def monitorear_ruta():
    data = request.json
    c_pos_raw = data.get('posicion_actual')
    c_dest_raw = data.get('destino')
    tipo_vehiculo = data.get('tipo_vehiculo', 'privado')
    paso_actual = data.get('paso', 0)
    ja_bloqueado = data.get('ja_bloqueado', False)

    if not c_pos_raw or not c_dest_raw:
        return jsonify({"error": "Selecciona punto de salida y destino válidos en el mapa."}), 400

    c_pos = ajustar_a_calle_real(c_pos_raw[0], c_pos_raw[1])
    c_dest = ajustar_a_calle_real(c_dest_raw[0], c_dest_raw[1])

    url = f"http://router.project-osrm.org/route/v1/driving/{c_pos[1]},{c_pos[0]};{c_dest[1]},{c_dest[0]}?overview=full&geometries=geojson&steps=true&alternatives=true"
    
    try:
        res = requests.get(url, headers={'User-Agent': 'NavAutoGlobal/1.0'}, timeout=5)
        if res.status_code == 200:
            datos = res.json()
            if "routes" in datos and len(datos["routes"]) > 0:
                ruta_principal_obj = datos["routes"][0]
                coords_principal = [[c[1], c[0]] for c in ruta_principal_obj["geometry"]["coordinates"]]
                tiempo_base = round(ruta_principal_obj["duration"] / 60, 1)
                dist = round(ruta_principal_obj["distance"] / 1000, 2)
                pasos_texto = formatear_instrucciones(ruta_principal_obj)

                if tipo_vehiculo == 'publico':
                    tiempo_base = round(tiempo_base * 1.2, 1)

                respuesta = {
                    "posicion_ajustada": c_pos,
                    "destino_ajustado": c_dest,
                    "ruta_base": coords_principal,
                    "tiempo": tiempo_base,
                    "distancia": dist,
                    "instrucciones": pasos_texto,
                    "re_enrutado": False
                }

                simular_evento = (not ja_bloqueado) and (paso_actual >= 2) and (random.random() < 0.45)

                if simular_evento:
                    idx_critico = min(2, len(coords_principal) - 1)
                    pt_congestion = coords_principal[idx_critico]

                    pt_desvio_lon = pt_congestion[1] + random.choice([0.0025, -0.0025])
                    pt_desvio_lat = pt_congestion[0] + random.choice([0.0025, -0.0025])
                    pt_desvio_calle = ajustar_a_calle_real(pt_desvio_lat, pt_desvio_lon)

                    url_desvio = f"http://router.project-osrm.org/route/v1/driving/{c_pos[1]},{c_pos[0]};{pt_desvio_calle[1]},{pt_desvio_calle[0]};{c_dest[1]},{c_dest[0]}?overview=full&geometries=geojson&steps=true"
                    res_desvio = requests.get(url_desvio, headers={'User-Agent': 'NavAutoGlobal/1.0'}, timeout=5)

                    if res_desvio.status_code == 200 and "routes" in res_desvio.json():
                        ruta_desvio_datos = res_desvio.json()["routes"][0]
                        coords_eficaz = [[c[1], c[0]] for c in ruta_desvio_datos["geometry"]["coordinates"]]
                        pasos_desvio = formatear_instrucciones(ruta_desvio_datos)
                        
                        tiempo_desvio = round(ruta_desvio_datos["duration"] / 60, 1)
                        tiempo_con_congestion = tiempo_base + 6.5
                        ahorro = round(tiempo_con_congestion - tiempo_desvio, 1)
                        if ahorro < 0.5:
                            ahorro = 1.8
                        tiempo_eficaz = max(round(tiempo_con_congestion - ahorro, 1), 1.0)
                    else:
                        coords_eficaz = coords_principal
                        pasos_desvio = pasos_texto
                        tiempo_eficaz = tiempo_base
                        ahorro = 2.0

                    respuesta["re_enrutado"] = True
                    respuesta["congestion"] = {
                        "nivel": "Congestión Severa Detectada",
                        "punto": pt_congestion,
                        "tramo_bloqueado": coords_principal[:idx_critico + 2],
                        "ruta_eficaz": coords_eficaz,
                        "instrucciones_eficaz": pasos_desvio,
                        "tiempo_eficaz": tiempo_eficaz,
                        "ahorro_tiempo": ahorro
                    }

                return jsonify(respuesta)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    return jsonify({"error": "No se encontró ruta accesible sobre las calles."}), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000)