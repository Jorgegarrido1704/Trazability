<?php

header('Content-Type: text/plain; charset=UTF-8');

$archivo = $_FILES['excel'] ?? null;
$hoja = $_POST['hoja'] ?? '';

if (is_string($hoja)) {
    $hoja = trim($hoja);
}

if (
    !$archivo ||
    $archivo['error'] !== UPLOAD_ERR_OK ||
    !is_string($hoja) ||
    stripos($hoja, 'Sch Wk') !== 0
) {
    http_response_code(400);
    exit('Sube un archivo Excel e indica una pestaña que empiece por Sch Wk.');
}

$nombre = basename(str_replace('\\', '/', $archivo['name']));
$extension = strtolower(pathinfo($nombre, PATHINFO_EXTENSION));

if (!in_array($extension, ['xlsb', 'xlsx'], true)) {
    http_response_code(400);
    exit('El archivo debe tener extensión .xlsb o .xlsx.');
}

$directorio = sys_get_temp_dir() . '/schedule-' . bin2hex(random_bytes(16));

if (!mkdir($directorio, 0700)) {
    http_response_code(500);
    exit('No se pudo preparar la carpeta temporal.');
}

$ruta = $directorio . '/' . $nombre;

try {
    if (!move_uploaded_file($archivo['tmp_name'], $ruta)) {
        throw new RuntimeException('No se pudo guardar el archivo subido.');
    }

    // Sustituye estas rutas por las de tu servidor.
  $comando = [
            '/usr/bin/env',
            '-u', 'LD_LIBRARY_PATH',
            '/usr/bin/python3',
            '/opt/lampp/htdocs/Trazability/scrips/load_shift.py',
            $ruta,
            '--sheet=' . $hoja,
            '--db=shift_schedule_db',
        ];  

    $descriptores = [
        0 => ['file', '/dev/null', 'r'],
        1 => ['pipe', 'w'],
        2 => ['redirect', 1],
    ];

    $proceso = proc_open($comando, $descriptores, $tuberias);

    if (!is_resource($proceso)) {
        throw new RuntimeException('No se pudo iniciar el importador.');
    }

    $salida = stream_get_contents($tuberias[1]);
    fclose($tuberias[1]);

    $codigo = proc_close($proceso);

if ($codigo !== 0) {
    openlog('importar-horario', LOG_PID, LOG_USER);
    syslog(LOG_ERR, "Python terminó con código {$codigo}:\n" . trim($salida));
    closelog();
        http_response_code(422);
        echo 'No se pudo importar la hoja. Verifica el nombre y el formato del Excel.';
    } else {
        echo 'Se importó la pestaña ' . $hoja . ' correctamente.';
    }
} catch (Throwable $error) {
    error_log($error->getMessage());
    http_response_code(500);
    echo 'No se pudo iniciar la importación.';
} finally {
    if (is_file($ruta)) {
        unlink($ruta);
    }
    rmdir($directorio);
}