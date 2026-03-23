package com.bsd.monitor

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import com.bsd.monitor.ui.RadarScreen
import com.bsd.monitor.ui.ScanScreen
import com.bsd.monitor.ui.theme.BackgroundDark
import com.bsd.monitor.ui.theme.BsdTheme
import com.bsd.monitor.viewmodel.BsdViewModel

private const val ROUTE_SCAN  = "scan"
private const val ROUTE_RADAR = "radar"

class MainActivity : ComponentActivity() {

    private val viewModel: BsdViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        setContent {
            BsdTheme(dynamicColor = false) {   // fixed dark scheme for helmet HUD
                Surface(
                    modifier = Modifier.fillMaxSize(),
                    color    = BackgroundDark
                ) {
                    BsdApp(viewModel = viewModel)
                }
            }
        }
    }
}

@Composable
fun BsdApp(viewModel: BsdViewModel) {
    val navController = rememberNavController()

    NavHost(
        navController    = navController,
        startDestination = ROUTE_SCAN
    ) {
        composable(ROUTE_SCAN) {
            ScanScreen(
                viewModel   = viewModel,
                onConnected = {
                    navController.navigate(ROUTE_RADAR) {
                        // Remove ScanScreen from back stack so back goes to system home
                        popUpTo(ROUTE_SCAN) { inclusive = false }
                        launchSingleTop = true
                    }
                }
            )
        }

        composable(ROUTE_RADAR) {
            // Intercept back press → show disconnect dialog inside RadarScreen
            BackHandler(enabled = true) {
                // RadarScreen manages its own disconnect dialog on back;
                // here we simply pop to scan after disconnect
                viewModel.disconnect()
                navController.popBackStack(ROUTE_SCAN, inclusive = false)
            }

            RadarScreen(
                viewModel   = viewModel,
                onDisconnect = {
                    navController.popBackStack(ROUTE_SCAN, inclusive = false)
                }
            )
        }
    }
}
