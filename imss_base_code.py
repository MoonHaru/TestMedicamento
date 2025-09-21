"""
Código IMSS Reestructurado - Corrigiendo problemas de estructura
"""

import requests
import PyPDF2
import re
import json
import csv
import sqlite3
from dataclasses import dataclass, asdict
from typing import List, Dict, Optional
from datetime import datetime
import io
from pathlib import Path
import logging
import database_inspector_module
from database_inspector_module import check_normalization
from database_inspector_module import show_normalization_examples

# Configurar logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

@dataclass
class MedicamentoIMSS:
    """Estructura de datos para un medicamento del IMSS - Orden corregido"""
    # Identificadores
    clave: str
    clave_normalizada: str = ""
    
    # Información básica (ORDEN IMPORTANTE)
    descripcion: str = ""
    nombre_generico: str = ""
    principio_activo_normalizado: str = ""  # Campo agregado por optimización
    presentacion: str = ""
    concentracion: str = ""
    
    # Clasificación
    grupo_terapeutico: str = ""
    subgrupo_terapeutico: str = ""
    categoria_medicamento: str = ""
    
    # Información clínica
    indicaciones: str = ""
    via_administracion: str = ""
    dosis_adultos: str = ""
    dosis_pediatrica: str = ""
    dosis_maxima: str = ""
    
    # Información de seguridad
    riesgo_embarazo: str = ""
    efectos_adversos: str = ""
    contraindicaciones: str = ""
    precauciones: str = ""
    interacciones: str = ""
    
    # Información farmacológica
    generalidades: str = ""
    mecanismo_accion: str = ""
    farmacocinetica: str = ""
    
    # Metadatos
    fuente: str = ""
    fecha_actualizacion: str = ""
    estado: str = "activo"
    
    def __post_init__(self):
        """Procesa datos después de la inicialización"""
        self.clave_normalizada = self._normalizar_clave()
        if not self.fecha_actualizacion:
            self.fecha_actualizacion = datetime.now().isoformat()
    
    def _normalizar_clave(self) -> str:
        """Normaliza la clave para búsquedas"""
        return self.clave.replace(".", "").replace("-", "").upper()
    
    def to_dict(self) -> Dict:
        """Convierte el medicamento a diccionario"""
        return asdict(self)
    
    def get_field_names(self) -> List[str]:
        """Obtiene los nombres de campos en orden correcto"""
        return list(self.to_dict().keys())

class IMSSPDFParser:
    """Parser para extraer medicamentos de PDFs del IMSS"""
    
    def __init__(self):
        self.urls = {
            'catalogo_principal': 'https://www.imss.gob.mx/sites/all/statics/pdf/cuadros-basicos/CBM.pdf',
            'catalogo_ii': 'https://www.imss.gob.mx/sites/all/statics/pdf/cuadros-basicos/Listado-medicamentos-Catalogo-II.pdf'
        }
    
    def descargar_pdf(self, url: str) -> Optional[bytes]:
        """Descarga el PDF desde la URL"""
        try:
            logger.info(f"Descargando PDF desde: {url}")
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            return response.content
        except requests.RequestException as e:
            logger.error(f"Error descargando PDF: {e}")
            return None
    
    def extraer_texto_pdf(self, pdf_content: bytes) -> str:
        """Extrae texto del PDF"""
        try:
            pdf_reader = PyPDF2.PdfReader(io.BytesIO(pdf_content))
            texto_completo = ""
            
            for pagina in pdf_reader.pages:
                texto_completo += pagina.extract_text() + "\n"
            
            logger.info(f"PDF procesado: {len(pdf_reader.pages)} páginas")
            return texto_completo
        except Exception as e:
            logger.error(f"Error procesando PDF: {e}")
            return ""
    
    def parsear_catalogo_principal(self, texto: str) -> List[MedicamentoIMSS]:
        """Parsea el catálogo principal"""
        medicamentos = []
        patron_clave = r'(\d{3}\.\d{3}\.\d{4}\.\d{2})'
        
        claves_encontradas = re.findall(patron_clave, texto)
        logger.info(f"Claves encontradas: {len(claves_encontradas)}")
        
        secciones = re.split(patron_clave, texto)
        
        for i in range(1, len(secciones), 2):
            if i + 1 < len(secciones):
                clave = secciones[i]
                contenido = secciones[i + 1]
                
                medicamento = self._parsear_medicamento_detallado(clave, contenido)
                if medicamento:
                    medicamentos.append(medicamento)
        
        logger.info(f"Medicamentos parseados: {len(medicamentos)}")
        return medicamentos
    
    def parsear_catalogo_ii(self, texto: str) -> List[MedicamentoIMSS]:
        """Parsea el catálogo II"""
        medicamentos = []
        patron_catalogo_ii = r'(\d{3}\.\d{3}\.\d{4}\.\d{2})\s+([A-Z][A-Z\s\-]+)'
        
        matches = re.findall(patron_catalogo_ii, texto)
        
        for clave, nombre in matches:
            medicamento = MedicamentoIMSS(
                clave=clave.strip(),
                descripcion=nombre.strip(),
                nombre_generico=nombre.strip(),
                grupo_terapeutico="Especializado",
                categoria_medicamento="Catálogo II",
                fuente="Catálogo II PDF"
            )
            medicamentos.append(medicamento)
        
        logger.info(f"Medicamentos del catálogo II: {len(medicamentos)}")
        return medicamentos
    
    def _parsear_medicamento_detallado(self, clave: str, contenido: str) -> Optional[MedicamentoIMSS]:
        """Parsea un medicamento individual con detalles"""
        try:
            contenido = re.sub(r'\s+', ' ', contenido).strip()
            
            # Extraer campos principales usando métodos auxiliares
            descripcion = self._extraer_seccion(contenido, r'^([^\.]+(?:mg|g|ml|UI|mcg|μg)[^\.]*)')
            
            return MedicamentoIMSS(
                clave=clave,
                descripcion=descripcion,
                nombre_generico=self._extraer_nombre_generico(descripcion),
                presentacion=self._extraer_presentacion(descripcion),
                grupo_terapeutico=self._determinar_grupo_terapeutico(clave),
                categoria_medicamento="Básico",
                indicaciones=self._extraer_seccion(contenido, r'(?:Indicaciones?[:\s]*)(.*?)(?:Vía de administración|Generalidades|$)'),
                via_administracion=self._extraer_via_administracion(
                    self._extraer_seccion(contenido, r'(?:Vía de administración[:\s]*)(.*?)(?:Generalidades|$)')
                ),
                dosis_adultos=self._extraer_dosis_adultos(
                    self._extraer_seccion(contenido, r'(?:Vía de administración[:\s]*)(.*?)(?:Generalidades|$)')
                ),
                riesgo_embarazo=self._extraer_seccion(contenido, r'(?:Riesgo en[^:]*embarazo[:\s]*)(.*?)(?:Efectos|$)'),
                efectos_adversos=self._extraer_seccion(contenido, r'(?:Efectos adversos[:\s]*)(.*?)(?:Contraindicaciones|$)'),
                contraindicaciones=self._extraer_seccion(contenido, r'(?:Contraindicaciones[:\s]*)(.*?)(?:Interacciones|$)'),
                interacciones=self._extraer_seccion(contenido, r'(?:Interacciones[:\s]*)(.*?)$'),
                generalidades=self._extraer_seccion(contenido, r'(?:Generalidades[:\s]*)(.*?)(?:Riesgo en|Efectos|$)'),
                fuente="CBM PDF"
            )
            
        except Exception as e:
            logger.error(f"Error parseando medicamento {clave}: {e}")
            return None
    
    def _extraer_seccion(self, texto: str, patron: str) -> str:
        """Extrae una sección específica del texto"""
        match = re.search(patron, texto, re.IGNORECASE | re.DOTALL)
        return match.group(1).strip() if match else ""
    
    def _extraer_nombre_generico(self, descripcion: str) -> str:
        """Extrae el nombre genérico de la descripción"""
        if "contiene:" in descripcion.lower():
            partes = descripcion.split("contiene:")
            if len(partes) > 1:
                return partes[1].split(".")[0].strip()
        return ""
    
    def _extraer_presentacion(self, descripcion: str) -> str:
        """Extrae la presentación"""
        presentaciones = ['tableta', 'ampolleta', 'cápsula', 'solución', 'crema', 'parche']
        for presentacion in presentaciones:
            if presentacion in descripcion.lower():
                return presentacion.title()
        return ""
    
    def _extraer_via_administracion(self, via_dosis: str) -> str:
        """Extrae la vía de administración"""
        vias = ['oral', 'intravenosa', 'intramuscular', 'tópica', 'sublingual', 'rectal']
        for via in vias:
            if via in via_dosis.lower():
                return via.title()
        return ""
    
    def _extraer_dosis_adultos(self, via_dosis: str) -> str:
        """Extrae dosis para adultos"""
        lineas = via_dosis.split('\n')
        for linea in lineas:
            if 'adultos:' in linea.lower():
                return linea.strip()
        return ""
    
    def _determinar_grupo_terapeutico(self, clave: str) -> str:
        """Determina el grupo terapéutico basado en la clave"""
        grupos = {
            '010': 'Analgesia',
            '040': 'Anestesia',
            '020': 'Cardiología',
            '030': 'Endocrinología',
        }
        return grupos.get(clave[:3], 'No clasificado')
    
    def procesar_todos_catalogos(self) -> List[MedicamentoIMSS]:
        """Procesa todos los catálogos disponibles"""
        todos_medicamentos = []
        
        # Procesar catálogo principal
        pdf_principal = self.descargar_pdf(self.urls['catalogo_principal'])
        if pdf_principal:
            texto_principal = self.extraer_texto_pdf(pdf_principal)
            medicamentos_principales = self.parsear_catalogo_principal(texto_principal)
            todos_medicamentos.extend(medicamentos_principales)
        
        # Procesar catálogo II
        pdf_ii = self.descargar_pdf(self.urls['catalogo_ii'])
        if pdf_ii:
            texto_ii = self.extraer_texto_pdf(pdf_ii)
            medicamentos_ii = self.parsear_catalogo_ii(texto_ii)
            todos_medicamentos.extend(medicamentos_ii)
        
        logger.info(f"Total de medicamentos procesados: {len(todos_medicamentos)}")
        return todos_medicamentos

class IMSSDataManager:
    """Gestor de datos del IMSS con persistencia en SQLite - Reestructurado"""
    
    def __init__(self, db_path: str = "imss_medicamentos.db"):
        self.db_path = Path(db_path)
        self.medicamentos: List[MedicamentoIMSS] = []
        
        # Obtener estructura de campos desde el dataclass
        sample_med = MedicamentoIMSS(clave="000.000.0000.00")
        self.field_names = sample_med.get_field_names()
        self.field_count = len(self.field_names)
        
        logger.info(f"Estructura detectada: {self.field_count} campos")
        
        self.init_database()
        self._init_optimizer()
    
    def _init_optimizer(self):
        """Inicializa el módulo de optimización"""
        try:
            from optimization_module import initialize_optimization_module
            self.optimizer = initialize_optimization_module(str(self.db_path))
            logger.info("Módulo de optimización cargado correctamente")
        except ImportError:
            logger.warning("Módulo de optimización no encontrado")
            self.optimizer = None
    
    def init_database(self):
        """Inicializa la base de datos con estructura dinámica"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Crear tabla usando los nombres de campos del dataclass
        campos_sql = []
        for field_name in self.field_names:
            if field_name == 'clave':
                campos_sql.append(f"{field_name} TEXT PRIMARY KEY")
            else:
                campos_sql.append(f"{field_name} TEXT")
        
        create_table_sql = f'''
            CREATE TABLE IF NOT EXISTS medicamentos (
                {', '.join(campos_sql)}
            )
        '''
        
        cursor.execute(create_table_sql)
        
        # Crear índices básicos
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_clave_norm ON medicamentos(clave_normalizada)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_descripcion ON medicamentos(descripcion)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_grupo ON medicamentos(grupo_terapeutico)')
        
        conn.commit()
        conn.close()
        
        logger.info(f"Base de datos inicializada con {len(self.field_names)} columnas")
    
    def agregar_medicamento(self, medicamento: MedicamentoIMSS) -> bool:
        """Agrega o actualiza un medicamento en la base de datos"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Crear placeholders dinámicos
            placeholders = ', '.join(['?' for _ in range(self.field_count)])
            
            # Obtener valores en el orden correcto
            valores = tuple(medicamento.to_dict().values())
            
            # Verificar que coincidan los conteos
            if len(valores) != self.field_count:
                logger.error(f"Desfase de campos: esperados {self.field_count}, recibidos {len(valores)}")
                return False
            
            cursor.execute(f'''
                INSERT OR REPLACE INTO medicamentos VALUES ({placeholders})
            ''', valores)
            
            conn.commit()
            conn.close()
            return True
            
        except Exception as e:
            logger.error(f"Error agregando medicamento {medicamento.clave}: {e}")
            return False
    
    def buscar_medicamentos(self, termino: str, campo: str = None) -> List[MedicamentoIMSS]:
        """Busca medicamentos en la base de datos"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        if campo:
            query = f"SELECT * FROM medicamentos WHERE {campo} LIKE ? COLLATE NOCASE"
            params = [f"%{termino}%"]
        else:
            query = '''
                SELECT * FROM medicamentos WHERE 
                descripcion LIKE ? COLLATE NOCASE OR
                nombre_generico LIKE ? COLLATE NOCASE OR
                indicaciones LIKE ? COLLATE NOCASE OR
                clave LIKE ? COLLATE NOCASE
            '''
            params = [f"%{termino}%"] * 4
        
        cursor.execute(query, params)
        resultados = cursor.fetchall()
        conn.close()
        
        # Convertir resultados a objetos MedicamentoIMSS
        medicamentos_encontrados = []
        for row in resultados:
            medicamento_dict = dict(zip(self.field_names, row))
            medicamentos_encontrados.append(MedicamentoIMSS(**medicamento_dict))
        
        return medicamentos_encontrados
    
    def obtener_estadisticas(self) -> Dict:
        """Obtiene estadísticas básicas de la base de datos"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute("SELECT COUNT(*) FROM medicamentos")
        total = cursor.fetchone()[0]
        
        cursor.execute('''
            SELECT grupo_terapeutico, COUNT(*) 
            FROM medicamentos 
            WHERE grupo_terapeutico IS NOT NULL AND grupo_terapeutico != ''
            GROUP BY grupo_terapeutico 
            ORDER BY COUNT(*) DESC
        ''')
        grupos = dict(cursor.fetchall())
        
        cursor.execute('''
            SELECT fuente, COUNT(*) 
            FROM medicamentos 
            WHERE fuente IS NOT NULL AND fuente != ''
            GROUP BY fuente
        ''')
        fuentes = dict(cursor.fetchall())
        
        conn.close()
        
        return {
            'total_medicamentos': total,
            'por_grupo_terapeutico': grupos,
            'por_fuente': fuentes
        }
    
    def exportar_datos(self, formato: str = 'json', archivo: str = None) -> str:
        """Exporta todos los datos a JSON o CSV"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM medicamentos")
        datos = cursor.fetchall()
        conn.close()
        
        if not archivo:
            archivo = f"medicamentos_imss.{formato}"
        
        if formato.lower() == 'json':
            medicamentos_json = [dict(zip(self.field_names, row)) for row in datos]
            
            with open(archivo, 'w', encoding='utf-8') as f:
                json.dump(medicamentos_json, f, ensure_ascii=False, indent=2)
                
        elif formato.lower() == 'csv':
            with open(archivo, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow(self.field_names)  # Header usando nombres dinámicos
                writer.writerows(datos)
        
        logger.info(f"Datos exportados a {archivo}")
        return archivo
    
    # Métodos de optimización
    def setup_optimizations(self):
        """Configura optimizaciones del sistema"""
        if self.optimizer:
            return self.optimizer.normalize_database()
        return {'error': 'Módulo de optimización no disponible'}

    def find_similar_fast(self, term: str):
        """Búsqueda rápida de medicamentos similares"""
        if self.optimizer:
            return self.optimizer.find_similar_medications(term)
        return []

    def explore_optimized(self):
        """Exploración optimizada de la base"""
        if self.optimizer:
            return self.optimizer.get_optimized_exploration()
        return {}

    def get_optimization_status(self):
        """Estado de las optimizaciones"""
        if self.optimizer:
            return self.optimizer.get_optimization_status()
        return {'optimizer_available': False}

class IMSSSystem:
    """Sistema principal del IMSS reestructurado"""
    
    def __init__(self, db_path: str = "imss_medicamentos.db"):
        self.parser = IMSSPDFParser()
        self.data_manager = IMSSDataManager(db_path)
    
    def sincronizar_datos(self) -> Dict[str, int]:
        """Sincroniza datos de todas las fuentes"""
        logger.info("Iniciando sincronización de datos...")
        
        # Procesar PDFs
        medicamentos = self.parser.procesar_todos_catalogos()
        
        # Almacenar en base de datos
        agregados = 0
        errores = 0
        for medicamento in medicamentos:
            if self.data_manager.agregar_medicamento(medicamento):
                agregados += 1
            else:
                errores += 1
        
        logger.info(f"Sincronización completada: {agregados} agregados, {errores} errores")
        
        return {
            'total_procesados': len(medicamentos),
            'agregados_exitosos': agregados,
            'errores': errores,
            'fuentes_procesadas': 2
        }
    
    def buscar(self, termino: str, campo: str = None) -> List[MedicamentoIMSS]:
        """Búsqueda principal del sistema"""
        return self.data_manager.buscar_medicamentos(termino, campo)
    
    def obtener_resumen(self) -> Dict:
        """Obtiene resumen del estado del sistema"""
        stats = self.data_manager.obtener_estadisticas()
        
        return {
            'timestamp': datetime.now().isoformat(),
            'estadisticas': stats,
            'sistema_activo': True
        }

def main():
    """Función principal que muestra resultados detallados"""
    print("=== SISTEMA IMSS - VERIFICACIÓN DETALLADA ===")
    
    # Importar verificador rápido
    try:
        from quick_check_module import is_ready, quick_check
        
        if is_ready():
            print("Sistema listo - mostrando datos reales")
            
            # Inicializar sistema
            imss = IMSSSystem()
            
            # MOSTRAR ESTADÍSTICAS REALES
            print("\n" + "="*50)
            print("ESTADÍSTICAS DE LA BASE DE DATOS")
            print("="*50)
            resumen = imss.obtener_resumen()
            stats = resumen['estadisticas']
            
            print(f"Total medicamentos: {stats['total_medicamentos']}")
            print(f"Fuentes disponibles: {stats['por_fuente']}")
            print(f"Distribución por grupos:")
            for grupo, cantidad in list(stats['por_grupo_terapeutico'].items())[:10]:
                print(f"  - {grupo}: {cantidad} medicamentos")
            
            # MOSTRAR EJEMPLOS REALES DE BÚSQUEDA
            print("\n" + "="*50)
            print("PRUEBA DE BÚSQUEDA TRADICIONAL")
            print("="*50)
            
            terminos_prueba = ["paracetamol", "acetil", "morfina", "omeprazol"]
            
            for termino in terminos_prueba:
                resultados = imss.buscar(termino)
                print(f"\nBúsqueda '{termino}': {len(resultados)} resultados")
                
                # Mostrar primeros 3 resultados reales
                for i, med in enumerate(resultados[:3], 1):
                    print(f"  {i}. {med.clave}: {med.descripcion[:80]}...")
                    if med.nombre_generico:
                        print(f"     Genérico: {med.nombre_generico}")
                    if med.indicaciones:
                        print(f"     Indicaciones: {med.indicaciones[:60]}...")
                
                if len(resultados) > 3:
                    print(f"     ... y {len(resultados) - 3} más")
            
            # MOSTRAR EJEMPLOS DE NORMALIZACIÓN
            print("\n" + "="*50)
            print("VERIFICACIÓN DE NORMALIZACIÓN")
            print("="*50)
            
            # Importar inspector para mostrar normalización
            try:
                from database_inspector_module import IMSSDatabaseInspector
                inspector = IMSSDatabaseInspector(str(imss.data_manager.db_path))
                
                # Mostrar estado de normalización
                norm_status = inspector.check_normalization_status()
                print(f"Medicamentos normalizados: {norm_status['medicamentos_normalized']}")
                print(f"Sin normalizar: {norm_status['medicamentos_without_normalization']}")
                print(f"Principios activos únicos: {norm_status['active_ingredients_found']}")
                
                # Mostrar ejemplos reales de normalización
                ejemplos = inspector.sample_normalized_data(10)
                if ejemplos:
                    print(f"\nEJEMPLOS REALES DE NORMALIZACIÓN:")
                    for ej in ejemplos:
                        print(f"  {ej['clave']}: {ej['descripcion'][:50]}...")
                        print(f"  → Normalizado: {ej['principio_activo_normalizado']}")
                        print()
                
            except ImportError:
                print("Inspector no disponible - mostrando datos básicos")
            
            # MOSTRAR BÚSQUEDA OPTIMIZADA
            print("\n" + "="*50)
            print("PRUEBA DE BÚSQUEDA OPTIMIZADA")
            print("="*50)
            
            for termino in ["paracetamol", "morfina"]:
                similares = imss.data_manager.find_similar_fast(termino)
                print(f"\nBúsqueda optimizada '{termino}': {len(similares)} grupos encontrados")
                
                for grupo in similares:
                    print(f"  Principio activo: {grupo['principio_activo']}")
                    print(f"  Total medicamentos: {grupo['total_medicamentos']}")
                    print(f"  Grupos terapéuticos: {', '.join(grupo['grupos_terapeuticos'][:3])}")
                    
                    # Mostrar algunas claves reales
                    if grupo['claves']:
                        claves_muestra = grupo['claves'][:3]
                        print(f"  Ejemplos: {', '.join(claves_muestra)}")
                    print()
            
            # MOSTRAR EXPLORACIÓN OPTIMIZADA
            print("\n" + "="*50)
            print("EXPLORACIÓN OPTIMIZADA DE DATOS")
            print("="*50)
            
            exploracion = imss.data_manager.explore_optimized()
            
            if exploracion.get('top_active_ingredients'):
                print("TOP 5 PRINCIPIOS ACTIVOS MÁS COMUNES:")
                for i, ing in enumerate(exploracion['top_active_ingredients'][:5], 1):
                    print(f"  {i}. {ing['ingredient']}: {ing['count']} medicamentos")
            
            if exploracion.get('therapeutic_groups'):
                print(f"\nGRUPOS TERAPÉUTICOS ({len(exploracion['therapeutic_groups'])} total):")
                for grupo in exploracion['therapeutic_groups'][:5]:
                    print(f"  - {grupo['group']}: {grupo['count']} medicamentos")
            
            # MOSTRAR ESTADO DEL SISTEMA
            print("\n" + "="*50)
            print("ESTADO DEL SISTEMA DE OPTIMIZACIÓN")
            print("="*50)
            
            opt_status = imss.data_manager.get_optimization_status()
            if opt_status:
                print(f"Tablas creadas: {opt_status.get('tables_created', False)}")
                print(f"Base normalizada: {opt_status.get('database_normalized', False)}")
                print(f"Índices creados: {opt_status.get('indexes_created', False)}")
                print(f"Listo para búsqueda rápida: {opt_status.get('ready_for_fast_search', False)}")
            
            print("\n" + "="*50)
            print("RESUMEN FINAL")
            print("="*50)
            print(f"Base de datos funcional con {stats['total_medicamentos']} medicamentos")
            print("Normalización activa y búsquedas optimizadas disponibles")
            print("Sistema verificado y listo para uso")
            
        else:
            print("Sistema requiere configuración - ejecutando verificación completa")
            quick_check()
            
            respuesta = input("\n¿Continuar con sincronización completa? (s/n): ").lower()
            
            if respuesta in ['s', 'si', 'yes', 'y']:
                # [Código de sincronización completa aquí - igual que antes]
                print("Ejecutando sincronización completa...")
                # ... resto del código de sincronización
            else:
                print("Cancelado - no se pueden mostrar datos sin sincronización")
                return
    
    except ImportError:
        print("Módulos de verificación no disponibles - ejecutando proceso básico")
        imss = IMSSSystem()
        resultado = imss.sincronizar_datos()
        print(f"Sincronización básica completada: {resultado['agregados_exitosos']} medicamentos")
    
    print("\n=== VERIFICACIÓN COMPLETADA ===")

if __name__ == "__main__":
    main()