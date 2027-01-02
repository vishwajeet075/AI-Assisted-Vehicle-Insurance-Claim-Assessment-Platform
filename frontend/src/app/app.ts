import { Component, OnInit, inject } from '@angular/core';
import { RouterOutlet } from '@angular/router';
import { BackendStatusService } from './core/backend-status.service';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet],
  templateUrl: './app.html',
  styleUrl: './app.scss'
})
export class App implements OnInit {
  readonly backendStatus = inject(BackendStatusService);

  ngOnInit(): void {
    this.backendStatus.warmUp();
  }
}
