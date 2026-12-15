<?php
require "../app/conection.php";

//Conection de tiempo de ruteo. 



echo "<table border='1' cellpadding='5' cellspacing='0' align='center' style='width: 60%;'>";
echo "<thead>";
//echo "<tr><th>PN</th><th>Work</th><th>Process Time (hrs)</th><th>Setup Time (hrs)</th></tr>";
echo "<tr><th>Numero de parte</th>
<th>Cables Espaciales</th><th>Cables Espaciales Set Up</th>
<th>Corte</th><th>Corte Set Up</th>
<th>Liberacion</th><th>Liberacion Set Up</th>
<th>Empalmes</th><th>Empalmes Set Up</th>
<th>Sub-Ensamble</th><th>Sub-Ensamble Set Up</th>
<th>Ensamble</th><th>Ensamble Set Up</th>
<th>Loom</th><th>Loom Set Up</th>
<th>Calidad</th><th>Calidad Set Up</th>
<th>Embarque</th><th>Embarque Set Up</th></tr>";
echo "</thead>";
echo "<tbody>";    

    
    $datos_de_trabajo= mysqli_query($con,"SELECT * FROM `tiemposderuteo`   ORDER BY pn ASC");
     $pn='';
    while ($row2 = mysqli_fetch_assoc($datos_de_trabajo)) {
          if($pn ===''){
               $pn = $row2['pn'];
          echo "<tr><td>{$pn}</td>";
          }elseif($pn !== '' && $pn !== $row2['pn']){
               $pn = $row2['pn'];
              echo "</tr><tr><td>{$pn}</td>";
          }
         $processtime = $row2['processtime'];
         $setupTime = $row2['setupTime'];
    echo "<td style='font-weight:bold;'>{$processtime}</td><td style='font-weight:bold;'>{$setupTime}</td>";
    }
   


echo "</tbody>";
echo "</table>";